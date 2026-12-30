"""Geometry in normalized coordinates of the complete uploaded image."""

from math import hypot, isfinite


EPSILON = 1e-8
FULL_IMAGE = (0, 0, 1, 1)


def box(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def sign(value):
    return int(value > EPSILON) - int(value < -EPSILON)


def on_segment(a, b, p):
    left, top, right, bottom = box(a, b)
    return (sign(cross(a, b, p)) == 0 and left - EPSILON <= p[0] <= right + EPSILON
            and top - EPSILON <= p[1] <= bottom + EPSILON)


def intersect(a, b, c, d):
    ac, ad, ca, cb = (sign(value) for value in (cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)))
    return (ac * ad == ca * cb == -1 or (not ac and on_segment(a, b, c)) or
            (not ad and on_segment(a, b, d)) or (not ca and on_segment(c, d, a)) or
            (not cb and on_segment(c, d, b)))


def valid_region(shape, points):
    if not all(len(point) == 2 and all(isfinite(value) and 0 <= value <= 1 for value in point) for point in points):
        return False
    if shape == "point":
        return len(points) == 1
    if shape == "rect":
        return len(points) == 2 and all(abs(a - b) > EPSILON for a, b in zip(*points))
    if shape != "polygon" or not 3 <= len(points) <= 64:
        return False
    twice_area = 0
    count = len(points)
    for index, a in enumerate(points):
        b = points[(index + 1) % count]
        twice_area += a[0] * b[1] - a[1] * b[0]
        for other in range(index + 1, count):
            c = points[other]
            if hypot(a[0] - c[0], a[1] - c[1]) <= EPSILON:
                return False
            if other == index + 1 or (index == 0 and other == count - 1):
                continue
            if intersect(a, b, c, points[(other + 1) % count]):
                return False
    return abs(twice_area) > 2 * EPSILON


def normalized_points(shape, points):
    normalized = [tuple(round(float(value), 12) + 0.0 for value in point) for point in points]
    if shape == "rect" and len(normalized) == 2:
        left, top, right, bottom = box(*normalized)
        return [(left, top), (right, bottom)]
    if shape == "polygon" and normalized:
        start = min(range(len(normalized)), key=normalized.__getitem__)
        ordered = normalized[start:] + normalized[:start]
        return min(ordered, ordered[:1] + ordered[:0:-1])
    return normalized


def within_frame(points, frame):
    left, top, right, bottom = frame
    return all(left <= x <= right and top <= y <= bottom for x, y in points)


def bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def boxes_overlap(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]
