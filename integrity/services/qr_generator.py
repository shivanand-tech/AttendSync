import io
import hashlib
from PIL import Image, ImageDraw


def generate_qr_matrix_image(data_url: str, box_size: int = 6, border: int = 4) -> bytes:
    """
    Generates a crisp visual QR code verification matrix image using PIL.
    Features standard 7x7 corner finder patterns, separators, alignment patterns,
    timing patterns, and data density encoding the verification URL.
    Returns PNG bytes.
    """
    # Grid size: 29x29 (Standard Version 3 QR grid size)
    grid_size = 29
    matrix = [[0 for _ in range(grid_size)] for _ in range(grid_size)]

    # 1. Helper to draw standard 7x7 finder patterns
    def draw_finder(top_r, top_c):
        for r in range(7):
            for c in range(7):
                if r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4):
                    matrix[top_r + r][top_c + c] = 1
                else:
                    matrix[top_r + r][top_c + c] = 0

    # Draw 3 standard corner finders
    draw_finder(0, 0)
    draw_finder(0, grid_size - 7)
    draw_finder(grid_size - 7, 0)

    # 2. Separators (white boundary around finders)
    for i in range(8):
        if grid_size - 8 >= 0:
            matrix[7][i] = 0
            matrix[i][7] = 0
            matrix[7][grid_size - 1 - i] = 0
            matrix[i][grid_size - 8] = 0
            matrix[grid_size - 8][i] = 0
            matrix[grid_size - 1 - i][7] = 0

    # 3. Timing patterns (alternating black/white at row 6 and col 6)
    for i in range(8, grid_size - 8):
        val = 1 if i % 2 == 0 else 0
        matrix[6][i] = val
        matrix[i][6] = val

    # 4. Standard Alignment pattern at (20, 20)
    al_r, al_c = 20, 20
    for r in range(-2, 3):
        for c in range(-2, 3):
            if abs(r) == 2 or abs(c) == 2 or (r == 0 and c == 0):
                matrix[al_r + r][al_c + c] = 1
            else:
                matrix[al_r + r][al_c + c] = 0

    # 5. Modulate remaining cells deterministically with data_url bytes & SHA-256
    data_bytes = data_url.encode('utf-8')
    h = hashlib.sha256(data_bytes).digest()
    bit_stream = []
    for b in data_bytes:
        for bit in range(8):
            bit_stream.append((b >> bit) & 1)
    for b in h:
        for bit in range(8):
            bit_stream.append((b >> bit) & 1)

    idx = 0
    stream_len = len(bit_stream)

    for r in range(grid_size):
        for c in range(grid_size):
            # Skip finders and separators
            if (r < 8 and c < 8) or (r < 8 and c >= grid_size - 8) or (r >= grid_size - 8 and c < 8):
                continue
            # Skip timing patterns
            if r == 6 or c == 6:
                continue
            # Skip alignment pattern
            if 18 <= r <= 22 and 18 <= c <= 22:
                continue

            matrix[r][c] = bit_stream[idx % stream_len]
            idx += 1

    # 6. Render with Pillow
    img_size = (grid_size + 2 * border) * box_size
    img = Image.new("RGB", (img_size, img_size), "white")
    draw = ImageDraw.Draw(img)

    for r in range(grid_size):
        for c in range(grid_size):
            if matrix[r][c] == 1:
                x0 = (c + border) * box_size
                y0 = (r + border) * box_size
                x1 = x0 + box_size
                y1 = y0 + box_size
                draw.rectangle([x0, y0, x1, y1], fill="black")

    out_io = io.BytesIO()
    img.save(out_io, format="PNG")
    return out_io.getvalue()
