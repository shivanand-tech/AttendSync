import math
from decimal import Decimal
from django.db.models import Count, Q
from academic.models import StudentProfile, Subject
from attendance.models import (
    AdjustmentStatus, AttendancePolicy, AttendanceRecord,
    CalculationRule, ClassSession, PhysicalAttendance, SessionStatus
)


class AttendanceCalculatorService:
    """
    Centralized attendance calculation engine for AttendSync.
    Guarantees mathematical precision, enforces policy configuration,
    keeps physical attendance separate from benefit adjustments, and provides
    projections for the 85% minimum attendance rule.
    """

    @staticmethod
    def get_effective_policy(department=None):
        """
        Retrieves the departmental policy or falls back to college default policy.
        """
        if department:
            policy = AttendancePolicy.objects.filter(department=department, is_active=True).first()
            if policy:
                return policy

        default_policy = AttendancePolicy.objects.filter(department__isnull=True, is_active=True).first()
        if default_policy:
            return default_policy

        # Return in-memory fallback policy if not yet saved in DB
        return AttendancePolicy(
            min_attendance_pct=Decimal('85.00'),
            od_calculation_rule=CalculationRule.COUNT_AS_PRESENT,
            medical_calculation_rule=CalculationRule.EXCLUDE_FROM_DENOMINATOR,
            healthy_threshold=Decimal('90.00'),
            warning_threshold=Decimal('75.00')
        )

    @classmethod
    def calculate_subject_attendance(cls, student, subject, policy=None):
        """
        Calculates attendance metrics for a student in a specific subject.
        """
        policy = policy or cls.get_effective_policy(student.department)

        # Conducted sessions for this subject in the student's cohort
        records = AttendanceRecord.objects.filter(
            student=student,
            session__subject=subject,
            session__status=SessionStatus.CONDUCTED
        ).select_related('session')

        total_conducted = records.count()
        physical_present = records.filter(physical_status=PhysicalAttendance.PRESENT).count()
        physical_absent = records.filter(physical_status=PhysicalAttendance.ABSENT).count()
        approved_od = records.filter(adjustment_status=AdjustmentStatus.APPROVED_OD).count()
        excused_medical = records.filter(adjustment_status=AdjustmentStatus.EXCUSED_MEDICAL).count()

        # Physical Attendance % (unaltered raw attendance)
        if total_conducted > 0:
            physical_pct = round((physical_present / total_conducted) * 100.0, 2)
        else:
            physical_pct = 100.0 if total_conducted == 0 else 0.0

        # Adjusted Attendance according to active Department Policy
        adjusted_present = physical_present
        adjusted_denominator = total_conducted

        # Apply OD calculation rule
        if policy.od_calculation_rule == CalculationRule.COUNT_AS_PRESENT:
            # OD only adds to numerator if the physical status was ABSENT (avoid double-counting)
            od_absent_count = records.filter(
                physical_status=PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.APPROVED_OD
            ).count()
            adjusted_present += od_absent_count
        elif policy.od_calculation_rule == CalculationRule.EXCLUDE_FROM_DENOMINATOR:
            od_absent_count = records.filter(
                physical_status=PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.APPROVED_OD
            ).count()
            adjusted_denominator -= od_absent_count

        # Apply Medical calculation rule
        if policy.medical_calculation_rule == CalculationRule.EXCLUDE_FROM_DENOMINATOR:
            medical_absent_count = records.filter(
                physical_status=PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.EXCUSED_MEDICAL
            ).count()
            adjusted_denominator -= medical_absent_count
        elif policy.medical_calculation_rule == CalculationRule.COUNT_AS_PRESENT:
            medical_absent_count = records.filter(
                physical_status=PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.EXCUSED_MEDICAL
            ).count()
            adjusted_present += medical_absent_count

        adjusted_denominator = max(0, adjusted_denominator)
        if adjusted_denominator > 0:
            adjusted_pct = round((adjusted_present / adjusted_denominator) * 100.0, 2)
        else:
            adjusted_pct = 100.0 if total_conducted == 0 else 0.0

        # Effective percentage used for official compliance
        effective_pct = adjusted_pct
        effective_present = adjusted_present
        effective_conducted = adjusted_denominator

        # Determine Status Band using unrounded precision
        min_pct = float(policy.min_attendance_pct)
        healthy_pct = float(policy.healthy_threshold)
        warning_pct = float(policy.warning_threshold)
        p = min_pct / 100.0

        raw_pct = (effective_present / effective_conducted * 100.0) if effective_conducted > 0 else 100.0
        is_shortage = (effective_present / effective_conducted < p) if effective_conducted > 0 else False

        if raw_pct >= healthy_pct:
            status_band = 'Healthy'
            status_class = 'chip-success'
        elif raw_pct >= min_pct:
            status_band = 'Minimum Met'
            status_class = 'chip-info'
        elif raw_pct >= warning_pct:
            status_band = 'Warning'
            status_class = 'chip-warning'
        else:
            status_band = 'Critical'
            status_class = 'chip-danger'

        # Calculation for 85% requirement using unrounded integers
        classes_needed, safe_bunk_margin, is_impossible, projection_notes = cls._calculate_classes_needed(
            effective_present, effective_conducted, target_pct=min_pct
        )

        return {
            'subject_id': subject.id,
            'subject_code': subject.code,
            'subject_name': subject.name,
            'code': subject.code,
            'name': subject.name,
            'credits': subject.credits,
            'total_conducted': total_conducted,
            'total': total_conducted,
            'physical_present': physical_present,
            'attended': physical_present,
            'physical_absent': physical_absent,
            'missed': physical_absent,
            'approved_od': approved_od,
            'excused_medical': excused_medical,
            'physical_percentage': physical_pct,
            'adjusted_percentage': adjusted_pct,
            'effective_percentage': effective_pct,
            'pct': effective_pct,
            'effective_present': effective_present,
            'effective_conducted': effective_conducted,
            'status_band': status_band,
            'status_class': status_class,
            'status': 'Safe' if not is_shortage else 'Critical',
            'is_shortage': is_shortage,
            'shortage_deficit': round(min_pct - effective_pct, 2) if is_shortage else 0.0,
            'classes_needed': classes_needed,
            'safe_bunk_margin': safe_bunk_margin,
            'safe_missable_classes': safe_bunk_margin,
            'is_impossible': is_impossible,
            'projection_notes': projection_notes,
        }

    @classmethod
    def calculate_overall_attendance(cls, student, policy=None):
        """
        Calculates student overall attendance across all subjects properly weighted by total sessions.
        Never averages percentages directly!
        """
        policy = policy or cls.get_effective_policy(student.department)

        # Retrieve all subjects applicable to student's semester or class section
        if student.class_section:
            subjects = Subject.objects.filter(
                department=student.department,
                semester=student.class_section.semester,
                is_active=True
            )
        else:
            subjects = Subject.objects.filter(
                department=student.department,
                semester=student.semester,
                is_active=True
            )

        subject_results = []
        agg_conducted = 0
        agg_physical_present = 0
        agg_physical_absent = 0
        agg_od = 0
        agg_medical = 0
        agg_effective_present = 0
        agg_effective_conducted = 0

        for subj in subjects:
            res = cls.calculate_subject_attendance(student, subj, policy)
            subject_results.append(res)
            agg_conducted += res['total_conducted']
            agg_physical_present += res['physical_present']
            agg_physical_absent += res['physical_absent']
            agg_od += res['approved_od']
            agg_medical += res['excused_medical']
            agg_effective_present += res['effective_present']
            agg_effective_conducted += res['effective_conducted']

        # Weighted Overall Percentages
        if agg_conducted > 0:
            overall_physical_pct = round((agg_physical_present / agg_conducted) * 100.0, 2)
        else:
            overall_physical_pct = 100.0 if agg_conducted == 0 else 0.0

        if agg_effective_conducted > 0:
            overall_adjusted_pct = round((agg_effective_present / agg_effective_conducted) * 100.0, 2)
        else:
            overall_adjusted_pct = 100.0 if agg_conducted == 0 else 0.0

        effective_overall_pct = overall_adjusted_pct
        min_pct = float(policy.min_attendance_pct)
        healthy_pct = float(policy.healthy_threshold)
        warning_pct = float(policy.warning_threshold)
        p = min_pct / 100.0

        raw_overall_pct = (agg_effective_present / agg_effective_conducted * 100.0) if agg_effective_conducted > 0 else 100.0
        is_shortage = (agg_effective_present / agg_effective_conducted < p) if agg_effective_conducted > 0 else False

        # Overall 85% classes needed calculation using exact integer session sums
        classes_needed, safe_bunk_margin, is_impossible, projection_notes = cls._calculate_classes_needed(
            agg_effective_present, agg_effective_conducted, target_pct=min_pct
        )

        # Status Band for Overall using unrounded raw ratio
        if raw_overall_pct >= healthy_pct:
            overall_status = 'Healthy'
            status_class = 'chip-success'
        elif raw_overall_pct >= min_pct:
            overall_status = 'Minimum Met'
            status_class = 'chip-info'
        elif raw_overall_pct >= warning_pct:
            overall_status = 'Warning'
            status_class = 'chip-warning'
        else:
            overall_status = 'Critical Shortage'
            status_class = 'chip-danger'

        return {
            'student_usn': student.usn,
            'student_name': student.full_name,
            'department_code': student.department.code if student.department else 'N/A',
            'policy': policy,
            'min_attendance_requirement': min_pct,
            'min_attendance_rule': min_pct,
            'total_conducted': agg_conducted,
            'total_classes': agg_conducted,
            'physical_present': agg_physical_present,
            'total_attended': agg_physical_present,
            'attended': agg_physical_present,
            'physical_absent': agg_physical_absent,
            'total_missed': agg_physical_absent,
            'missed': agg_physical_absent,
            'approved_od': agg_od,
            'excused_medical': agg_medical,
            'physical_percentage': overall_physical_pct,
            'adjusted_percentage': overall_adjusted_pct,
            'effective_percentage': effective_overall_pct,
            'attendance_percentage': effective_overall_pct,
            'effective_present': agg_effective_present,
            'effective_conducted': agg_effective_conducted,
            'status_band': overall_status,
            'status_class': status_class,
            'is_shortage': is_shortage,
            'shortage_deficit': round(min_pct - effective_overall_pct, 2) if is_shortage else 0.0,
            'classes_needed': classes_needed,
            'classes_needed_text': projection_notes,
            'safe_bunk_margin': safe_bunk_margin,
            'safe_margin': safe_bunk_margin,
            'is_impossible': is_impossible,
            'projection_notes': projection_notes,
            'subject_details': subject_results,
            'subject_attendance': subject_results,
            'has_data': agg_conducted > 0,
        }

    @staticmethod
    def _calculate_classes_needed(present, conducted, target_pct=85.0, planned_total_sessions=None):
        """
        Calculates:
        1. How many consecutive future classes the student must attend to reach target_pct (85%).
        2. How many classes can be safely missed without dropping below target_pct.
        3. Whether reaching target_pct is mathematically impossible within planned sessions.
        Uses exact unrounded float ratio guarded with 9-decimal rounding to eliminate float jitter.
        """
        p = float(target_pct) / 100.0

        if conducted == 0:
            return 0, 0, False, "No sessions conducted yet."

        current_ratio = present / conducted

        if current_ratio >= p:
            # Student is above or equal to requirement
            # Safe bunk margin formula: floor((present - p * conducted) / p)
            raw_margin = (present - (p * conducted)) / p
            safe_margin = int(math.floor(round(raw_margin, 9)))
            safe_margin = max(0, safe_margin)
            return 0, safe_margin, False, f"Above requirement. You can safely miss up to {safe_margin} upcoming classes."

        else:
            # Student is below target: (present + x) / (conducted + x) >= p
            # x = ceil( (p * conducted - present) / (1 - p) )
            val = ((p * conducted) - present) / (1.0 - p)
            needed = int(math.ceil(round(val, 9)))
            needed = max(1, needed)

            # Check impossibility if planned_total_sessions is known
            is_impossible = False
            notes = f"Attend the next {needed} consecutive classes to reach {target_pct:.1f}%."

            if planned_total_sessions and planned_total_sessions > conducted:
                remaining_sessions = planned_total_sessions - conducted
                max_achievable = (present + remaining_sessions) / planned_total_sessions * 100.0
                if max_achievable < target_pct:
                    is_impossible = True
                    notes = (
                        f"CRITICAL: Mathematically impossible to reach {target_pct:.1f}%. "
                        f"Even with 100% attendance in the remaining {remaining_sessions} classes, "
                        f"your maximum possible attendance is {max_achievable:.1f}%."
                    )
                else:
                    notes += f" ({remaining_sessions} scheduled classes remaining in semester)."

            return needed, 0, is_impossible, notes

    @classmethod
    def simulate_what_if(cls, student, additional_attended, additional_missed, subject=None):
        """
        What-if simulator for students to forecast attendance percentage
        based on hypothetical upcoming classes without modifying database records.
        Formula: Projected = ((A + X) / (C + X + Y)) * 100
        """
        if isinstance(additional_attended, bool) or isinstance(additional_missed, bool):
            raise ValueError("Class counts must be non-negative whole numbers.")
        if not isinstance(additional_attended, int) or not isinstance(additional_missed, int):
            raise ValueError("Class counts must be non-negative whole numbers.")
        if additional_attended < 0 or additional_missed < 0:
            raise ValueError("Class counts cannot be negative.")

        if subject:
            base = cls.calculate_subject_attendance(student, subject)
            curr_present = base['effective_present']
            curr_conducted = base['effective_conducted']
            policy = cls.get_effective_policy(student.department)
        else:
            base = cls.calculate_overall_attendance(student)
            curr_present = base.get('effective_present', base['physical_present'])
            curr_conducted = base.get('effective_conducted', base['total_conducted'])
            policy = base.get('policy') or cls.get_effective_policy(student.department)

        new_present = curr_present + additional_attended
        new_conducted = curr_conducted + additional_attended + additional_missed

        if new_conducted > 0:
            raw_pct = (new_present / new_conducted) * 100.0
            simulated_pct = round(raw_pct, 2)
        else:
            raw_pct = 100.0
            simulated_pct = 100.0

        min_pct = float(policy.min_attendance_pct)
        healthy_pct = float(policy.healthy_threshold)
        p = min_pct / 100.0
        is_compliant = (new_present / new_conducted >= p) if new_conducted > 0 else True

        if new_conducted == 0:
            max_safe_missed = 0
            classes_needed = 0
            status_label = 'Healthy Attendance'
        elif is_compliant:
            raw_margin = (new_present / p) - new_conducted
            max_safe_missed = max(0, int(math.floor(round(raw_margin, 9))))
            classes_needed = 0
            status_label = 'Healthy Attendance' if raw_pct >= healthy_pct else 'Meets College Requirement'
        else:
            max_safe_missed = 0
            raw_needed = ((p * new_conducted) - new_present) / (1.0 - p)
            classes_needed = max(1, int(math.ceil(round(raw_needed, 9))))
            status_label = 'Attendance Shortage'

        return {
            'current_present': curr_present,
            'current_conducted': curr_conducted,
            'simulated_present': new_present,
            'simulated_conducted': new_conducted,
            'simulated_percentage': simulated_pct,
            'target_percentage': min_pct,
            'is_compliant': is_compliant,
            'status_label': status_label,
            'max_safe_missed': max_safe_missed,
            'classes_needed': classes_needed,
            'gain_loss': round(simulated_pct - base['effective_percentage'], 2),
            # Aliases for template convenience
            'projected_present': new_present,
            'projected_conducted': new_conducted,
            'projected_percentage': simulated_pct,
            'percentage_delta': round(simulated_pct - base['effective_percentage'], 2),
            'meets_85_threshold': is_compliant,
        }
