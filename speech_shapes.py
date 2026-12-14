"""Shared measurements for the speech planner and the projected face."""

# The 16 textures come from the same filmed performer. Each measurement is in
# the head's own coordinates. Frame, centre X, half width, commissures Y,
# vermilion border and aperture, then target width, gap, protrusion and jaw.
# Geometry is interpolated BEFORE shading, so edges travel instead of dissolving.
MEASUREMENTS = (
    (9,    0,46,41, 30,40,40.4,61, 45,  .1, 0, 0),  # relaxed
    (76,  -2,47,48, 36,46,46.3,54, 46,  .1, 1, 1),  # pressed M B P
    (99,  -1,44,44, 33,43,46,62,   44, 2.8, 0, 3),  # parting
    (70,  -1,47,43, 28,41,50,66,   46, 8.0, 0, 7),  # neutral
    (80,  -5,50,42, 30,42,61,79,   50,  23, 0,19),  # A
    (58,   0,47,46, 31,43,57,75,   43,  17, 1,15),  # open
    (122, -2,43,46, 32,41,53,71,   39,  14, 4,12),  # O
    (6,    1,40,45, 34,44,50,72,   34, 8.5, 6, 6),  # U
    (93,  -2,39,43, 29,42,46,67,   35, 3.8, 7, 3),  # W
    (52,  -1,48,43, 27,40,53,72,   48,10.5, 0, 8),  # front vowel
    (212, -1,48,43, 29,41,56,75,   51,11.5, 0, 9),  # spread EE
    (235, -1,47,44, 31,42,55,72,   46, 7.0, 0, 4),  # lower lip against teeth
    (191,  0,44,49, 33,45,59,77,   45,10.0, 0, 8),  # tongue
    (20,   0,46,42, 26,38,47,65,   47, 6.5, 0, 5),  # S
    (126, -2,43,45, 31,42,53,74,   43,11.5, 2,10),  # back vowel
    (45,  -1,44,39, 25,36,38,58,   39, 2.8, 5, 3),  # SH
)
