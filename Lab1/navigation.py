import argparse
import heapq
import math
import os
import time

import numpy as np
from PIL import Image
from picamera2 import Picamera2
from tflite_runtime.interpreter import Interpreter
from picarx import Picarx


DEFAULT_GOAL = (0.0, 150.0)
GOAL_TOLERANCE_CM = 6
MAX_PLANNING_ITERATIONS = 400

GRID_MARGIN_CM = 50
SCAN_START_ANGLE = -60
SCAN_END_ANGLE = 60
SCAN_STEP = 12
SCAN_COUNT = 1
MAX_RANGE_CM = 150
SERVO_SETTLE_TIME = 0.08
CAM_TILT_ANGLE_DEG = 15
MAX_INTERPOLATION_GAP_CM = 15
CAR_CLEAR_RADIUS_CM = 5
SENSOR_OFFSET_RIGHT_CM = -10

OBSTACLE_CLEARANCE_CM = 20
LOOKAHEAD_CM = 4
STEP_SIZE_CM = 30
FOLLOW_STEPS_BEFORE_RESCAN = 1

BLIND_SPOT_NEAR_CM = 10
BLIND_SPOT_FAR_CM = 20
SAFETY_STOP_CM = BLIND_SPOT_FAR_CM
SAFETY_ABORT_LIMIT = 1
NO_PATH_RETRY_LIMIT = 3
RECOVERY_BACKUP_CM = 30
BEHIND_WAYPOINT_DEG = 120
BEHIND_STREAK_LIMIT = 3
EVADE_PAN_DEG = 35
EVADE_DIRECTION = -1
EVADE_ARC_S = 0.8

DRIVE_POWER = 40
SLOW_ZONE_CM = 35
SLOW_POWER = 35
KICK_POWER = 70
KICK_TIME_S = 0.08
STEER_MAX_DEG = 20
STEER_GAIN = 0.5
STEER_SIGN = 1
TURN_STEER_THRESHOLD_DEG = 5
TURN_DURATION_SCALE = 0.5
CM_PER_SEC = 20.0
WHEELBASE_CM = 9.5
CONTROL_DT_S = 0.05

DISPLAY_SCALE_CM = 2
DISPLAY_HALF_WINDOW_CM = 100

CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LABEL_PATH = os.path.join(BASE_DIR, "coco_labels.txt")
MODEL_PATH = os.path.join(BASE_DIR, "detect.tflite")
DETECTION_CONF_THRESHOLD = 0.4
STOP_SIGN_LABEL = "stop sign"
PERSON_LABEL = "person"
STOP_SIGN_HALT_SECONDS = 2.0
PERSON_POLL_INTERVAL_S = 0.3


class Localization:
    def __init__(self, x_cm=0.0, y_cm=0.0, theta_deg=0.0):
        self.x = x_cm
        self.y = y_cm
        self.theta = theta_deg % 360

    def integrate_bicycle(self, speed_cm_s, steer_deg, dt_s):
        theta_rad = math.radians(self.theta)
        dtheta_deg = math.degrees(
            (speed_cm_s / WHEELBASE_CM) * math.tan(math.radians(steer_deg))
        ) * dt_s
        self.x += speed_cm_s * dt_s * math.sin(theta_rad)
        self.y += speed_cm_s * dt_s * math.cos(theta_rad)
        self.theta = (self.theta + dtheta_deg) % 360


def sensor_origin(loc):
    theta = math.radians(loc.theta)
    return (loc.x + SENSOR_OFFSET_RIGHT_CM * math.cos(theta),
            loc.y - SENSOR_OFFSET_RIGHT_CM * math.sin(theta))


class OccupancyGrid:
    def __init__(self, target_xy):
        half_extent = max(abs(target_xy[0]), abs(target_xy[1])) + GRID_MARGIN_CM
        self.size = int(2 * half_extent)
        self.origin_offset = self.size // 2
        self.grid = np.zeros((self.size, self.size), dtype=np.uint8)

    def world_to_index(self, x_cm, y_cm):
        col = int(round(x_cm)) + self.origin_offset
        row = int(round(y_cm)) + self.origin_offset
        return (max(0, min(self.size - 1, row)),
                max(0, min(self.size - 1, col)))

    def index_to_world(self, row, col):
        return col - self.origin_offset, row - self.origin_offset

    def reset(self):
        self.grid[:] = 0

    def _cells_along(self, p1, p2):
        r1, c1 = self.world_to_index(*p1)
        r2, c2 = self.world_to_index(*p2)
        steps = max(abs(r2 - r1), abs(c2 - c1), 1)
        return [(round(r1 + (r2 - r1) * i / steps), round(c1 + (c2 - c1) * i / steps))
                for i in range(steps + 1)]

    def cells_from_points(self, filtered_points):
        cells = set()
        prev = None
        for _angle, point in filtered_points:
            if point is None:
                prev = None
                continue
            cells.add(self.world_to_index(*point))
            if prev is not None and math.hypot(point[0] - prev[0],
                                               point[1] - prev[1]) <= MAX_INTERPOLATION_GAP_CM:
                cells.update(self._cells_along(prev, point))
            prev = point
        return cells

    def clear_around(self, cell, radius=CAR_CLEAR_RADIUS_CM):
        r, c = cell
        self.grid[max(0, r - radius):r + radius + 1,
                  max(0, c - radius):c + radius + 1] = 0

    def inflated(self, clearance_cm=OBSTACLE_CLEARANCE_CM):
        k = max(int(clearance_cm), 1)
        out = self.grid.copy()
        h, w = out.shape
        for y, x in zip(*np.nonzero(self.grid)):
            out[max(0, y - k):min(h, y + k + 1), max(0, x - k):min(w, x + k + 1)] = 1
        return out

    def print_ascii(self, path, start_cell, goal_cell,
                    half_window_cm=DISPLAY_HALF_WINDOW_CM, scale=DISPLAY_SCALE_CM):
        scale = max(int(scale), 1)
        cy, cx = start_cell
        y0, y1 = max(0, cy - half_window_cm), min(self.size, cy + half_window_cm)
        x0, x1 = max(0, cx - half_window_cm), min(self.size, cx + half_window_cm)

        gy = max(y0, min(y1 - 1, goal_cell[0]))
        gx = max(x0, min(x1 - 1, goal_cell[1]))
        goal_char = 'g' if (gy, gx) != tuple(goal_cell) else 'G'
        path_cells = set(path) if path else set()

        for by in range(y1 - 1, y0 - 1, -scale):
            by0 = max(y0, by - scale + 1)
            row = []
            for bx in range(x0, x1, scale):
                bx1 = min(x1, bx + scale)
                ch, has_obstacle = '.', False
                for y in range(by0, by + 1):
                    for x in range(bx, bx1):
                        if (y, x) == tuple(start_cell):
                            ch = 'C'
                        elif (y, x) == (gy, gx) and ch != 'C':
                            ch = goal_char
                        elif (y, x) in path_cells and ch not in ('C', 'G', 'g'):
                            ch = 'P'
                        elif self.grid[y, x]:
                            has_obstacle = True
                if ch == '.' and has_obstacle:
                    ch = '1'
                row.append(ch)
            print(''.join(row))


def compute_scan_points(px, loc):
    sx, sy = sensor_origin(loc)
    points = []
    for angle in range(SCAN_START_ANGLE, SCAN_END_ANGLE + 1, SCAN_STEP):
        px.set_cam_pan_angle(angle)
        time.sleep(SERVO_SETTLE_TIME)
        distance = px.ultrasonic.read()
        if distance is None or distance <= 0 or distance > MAX_RANGE_CM:
            points.append((angle, None))
            continue
        bearing = math.radians((loc.theta + angle) % 360)
        points.append((angle, (sx + distance * math.sin(bearing),
                               sy + distance * math.cos(bearing))))
    px.set_cam_pan_angle(0)
    return points


def filter_solid_points(raw_points):
    n = len(raw_points)

    def close(p, q):
        return q is not None and math.hypot(p[0] - q[0], p[1] - q[1]) <= MAX_INTERPOLATION_GAP_CM

    filtered = []
    for i, (angle, point) in enumerate(raw_points):
        keep = point is not None and (
            (i > 0 and close(point, raw_points[i - 1][1])) or
            (i < n - 1 and close(point, raw_points[i + 1][1])))
        filtered.append((angle, point if keep else None))
    return filtered


def scan_map(px, loc, occupancy):
    occupancy.reset()
    counts = {}
    for _ in range(SCAN_COUNT):
        raw = compute_scan_points(px, loc)
        for cell in occupancy.cells_from_points(filter_solid_points(raw)):
            counts[cell] = counts.get(cell, 0) + 1
    threshold = SCAN_COUNT // 2 + 1
    for (r, c), n in counts.items():
        if n >= threshold:
            occupancy.grid[r, c] = 1


NEIGHBORS = [(-1, 0), (1, 0), (0, -1), (0, 1)]


def heuristic(a, goal, start):
    h = abs(a[0] - goal[0]) + abs(a[1] - goal[1])
    cross = abs((a[1] - goal[1]) * (start[0] - goal[0]) - (start[1] - goal[1]) * (a[0] - goal[0]))
    return h + cross * 0.001


def a_star(grid, start, goal):
    rows, cols = grid.shape
    open_heap = [(0, start)]
    came_from = {}
    g_score = {start: 0.0}
    visited = set()

    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current in visited:
            continue
        visited.add(current)

        if current == goal:
            path = [current]
            while current in came_from:
                current = came_from[current]
                path.append(current)
            return path[::-1]

        for dy, dx in NEIGHBORS:
            ny, nx = current[0] + dy, current[1] + dx
            if not (0 <= ny < rows and 0 <= nx < cols) or grid[ny, nx]:
                continue
            neighbor = (ny, nx)
            g = g_score[current] + 1.0
            if g < g_score.get(neighbor, float("inf")):
                came_from[neighbor] = current
                g_score[neighbor] = g
                heapq.heappush(open_heap, (g + heuristic(neighbor, goal, start), neighbor))
    return None


def lookahead_cell(path, idx, max_cm=LOOKAHEAD_CM, turn_thresh_deg=35):
    end = min(idx + max_cm, len(path) - 1)
    if end <= idx:
        return path[end]

    def heading(i, j):
        return math.atan2(path[j][1] - path[i][1], path[j][0] - path[i][0])

    base = heading(max(idx - 1, 0), idx)
    aim = idx
    for j in range(idx + 1, end + 1):
        turn = abs(((math.degrees(heading(j - 1, j) - base) + 180) % 360) - 180)
        if turn > turn_thresh_deg:
            break
        aim = j
    return path[aim]


class ObjectDetection:
    def __init__(self):
        self.labels = self._load_labels(LABEL_PATH)

        self.interpreter = Interpreter(model_path=MODEL_PATH)
        self.interpreter.allocate_tensors()
        self.input_details = self.interpreter.get_input_details()
        self.output_details = self.interpreter.get_output_details()
        self.input_height = self.input_details[0]["shape"][1]
        self.input_width = self.input_details[0]["shape"][2]
        self.floating_model = (self.input_details[0]["dtype"] == np.float32)

        self.camera = Picamera2()
        self.camera.configure(self.camera.create_preview_configuration(
            main={"size": (CAMERA_WIDTH, CAMERA_HEIGHT), "format": "RGB888"}))
        self.camera.start()
        time.sleep(1)

    @staticmethod
    def _load_labels(path):
        labels = {}
        with open(path, "r") as f:
            for line in f:
                parts = line.strip().split(maxsplit=1)
                if len(parts) == 2:
                    labels[int(parts[0])] = parts[1]
        return labels

    def detect_objects(self, image):
        image = image.resize((self.input_width, self.input_height), Image.Resampling.LANCZOS)
        input_data = np.expand_dims(np.asarray(image), axis=0)

        if self.floating_model:
            input_data = (np.float32(input_data) - 127.5) / 127.5
        else:
            dtype = self.input_details[0]["dtype"]
            if input_data.dtype != dtype:
                input_data = input_data.astype(dtype)

        self.interpreter.set_tensor(self.input_details[0]["index"], input_data)
        self.interpreter.invoke()

        boxes = self.interpreter.get_tensor(self.output_details[0]["index"])
        classes = self.interpreter.get_tensor(self.output_details[1]["index"])
        scores = self.interpreter.get_tensor(self.output_details[2]["index"])

        results = []
        for i, score in enumerate(scores[0]):
            if score < DETECTION_CONF_THRESHOLD:
                continue
            class_id = int(classes[0][i])
            results.append({"label": self.labels.get(class_id, str(class_id)),
                            "score": float(score), "box": boxes[0][i]})
        return results

    def show_us_the_bolt(self):
        frame = self.camera.capture_array()[:, :, ::-1]
        return self.detect_objects(Image.fromarray(frame).convert("RGB"))

    def close(self):
        try:
            self.camera.stop()
        except Exception:
            pass


class Car:
    def __init__(self, px, target=DEFAULT_GOAL):
        self.px = px
        self.target = target
        self.px.set_dir_servo_angle(0)
        self.px.set_cam_tilt_angle(CAM_TILT_ANGLE_DEG)

        self.object_detection = ObjectDetection()
        self.loc = Localization()
        self.map = OccupancyGrid(target)
        self.ahead_distance = None

        print(f"Destination set to {target}. Map covers "
              f"+/-{self.map.size // 2}cm around the start point.")

    def stop(self):
        self.px.stop()
        self.px.set_dir_servo_angle(0)

    def _current_labels(self):
        detections = self.object_detection.show_us_the_bolt()
        for d in detections:
            print("Detected:", d["label"], "confidence:", round(d["score"], 2))
        return [d["label"] for d in detections]

    def _handle_stop_sign_if_present(self):
        if STOP_SIGN_LABEL in self._current_labels():
            print("Stop sign seen -- halting.")
            self.stop()
            time.sleep(STOP_SIGN_HALT_SECONDS)
            print("Stop sign cleared -- continuing.")

    def _wait_for_person_to_clear(self):
        if PERSON_LABEL in self._current_labels():
            print("Person seen -- waiting for them to clear.")
            self.stop()
            while True:
                time.sleep(PERSON_POLL_INTERVAL_S)
                if PERSON_LABEL not in self._current_labels():
                    break
            print("Person cleared -- continuing.")

    def _reached_goal(self):
        return math.hypot(self.target[0] - self.loc.x,
                          self.target[1] - self.loc.y) <= GOAL_TOLERANCE_CM

    def _bearing_error_deg(self, target_x, target_y):
        heading = math.degrees(math.atan2(target_x - self.loc.x, target_y - self.loc.y)) % 360
        return ((heading - self.loc.theta + 180) % 360) - 180

    def _desired_steer(self, target_x, target_y):
        error = self._bearing_error_deg(target_x, target_y)
        return max(-STEER_MAX_DEG, min(STEER_MAX_DEG, STEER_GAIN * error))

    def _read_at(self, pan_deg):
        self.px.set_cam_pan_angle(pan_deg)
        time.sleep(SERVO_SETTLE_TIME)
        distance = self.px.ultrasonic.read()
        self.px.set_cam_pan_angle(0)
        if distance is None or distance <= 0:
            return MAX_RANGE_CM
        return distance

    def _safety_clear_ahead(self, pan_angles=(0,)):
        nearest = None
        blocked = False
        for pan in pan_angles:
            pan = max(SCAN_START_ANGLE, min(SCAN_END_ANGLE, pan))
            self.px.set_cam_pan_angle(pan)
            time.sleep(SERVO_SETTLE_TIME)
            distance = self.px.ultrasonic.read()
            if distance is not None and distance > 0:
                nearest = distance if nearest is None else min(nearest, distance)
                if distance < SAFETY_STOP_CM:
                    blocked = True
        self.px.set_cam_pan_angle(0)
        self.ahead_distance = nearest
        return not blocked

    def _integrate_for(self, speed, steer, duration):
        t_end = time.time() + duration
        while time.time() < t_end:
            self.loc.integrate_bicycle(speed, steer, dt_s=CONTROL_DT_S)
            time.sleep(CONTROL_DT_S)

    def _drive_arc(self, steer, power, speed, duration):
        self.px.set_dir_servo_angle(steer)
        if power < KICK_POWER:
            self.px.forward(KICK_POWER)
            time.sleep(KICK_TIME_S)
            self.loc.integrate_bicycle(speed, steer, dt_s=KICK_TIME_S)
            duration = max(duration - KICK_TIME_S, 0.0)
        self.px.forward(power)
        self._integrate_for(speed, steer, duration)
        self.stop()

    def _drive_toward(self, target_x, target_y, hop_cm):
        distance = min(math.hypot(target_x - self.loc.x, target_y - self.loc.y), hop_cm)
        if distance < 1e-6:
            return
        steer = STEER_SIGN * self._desired_steer(target_x, target_y)

        power = DRIVE_POWER
        if self.ahead_distance is not None and 0 < self.ahead_distance < SLOW_ZONE_CM:
            power = SLOW_POWER
        speed = CM_PER_SEC * power / DRIVE_POWER

        duration = distance / speed
        if abs(steer) > TURN_STEER_THRESHOLD_DEG:
            duration *= TURN_DURATION_SCALE
        self._drive_arc(steer, power, speed, duration)

    def _back_up(self, distance_cm):
        self.px.set_dir_servo_angle(0)
        self.px.backward(DRIVE_POWER)
        self._integrate_for(-CM_PER_SEC, 0.0, distance_cm / CM_PER_SEC)
        self.px.stop()

    def _evade(self):
        left = self._read_at(-EVADE_PAN_DEG)
        right = self._read_at(EVADE_PAN_DEG)
        if max(left, right) < BLIND_SPOT_NEAR_CM:
            print("Boxed in on both sides -- backing up.")
            self._back_up(RECOVERY_BACKUP_CM)
            return
        side = (1 if right >= left else -1) * EVADE_DIRECTION
        print(f"Evading {'right' if side > 0 else 'left'} (L={left} R={right}).")
        self._drive_arc(STEER_SIGN * side * STEER_MAX_DEG, DRIVE_POWER, CM_PER_SEC,
                        KICK_TIME_S + EVADE_ARC_S)

    def _plan(self):
        scan_map(self.px, self.loc, self.map)
        start_cell = self.map.world_to_index(self.loc.x, self.loc.y)
        self.map.clear_around(start_cell)
        inflated = self.map.inflated()
        sr, sc = start_cell
        inflated[max(0, sr - CAR_CLEAR_RADIUS_CM):sr + CAR_CLEAR_RADIUS_CM + 1,
                 max(0, sc - CAR_CLEAR_RADIUS_CM):sc + CAR_CLEAR_RADIUS_CM + 1] = 0
        goal_cell = self.map.world_to_index(*self.target)
        path = a_star(inflated, start_cell, goal_cell)
        self.map.print_ascii(path, start_cell, goal_cell)
        return path

    def drive_to(self, max_iterations=MAX_PLANNING_ITERATIONS):
        iterations = 0
        no_path_streak = safety_streak = behind_streak = 0

        while iterations < max_iterations:
            self._wait_for_person_to_clear()
            self._handle_stop_sign_if_present()
            if self._reached_goal():
                print("Goal reached.")
                self.stop()
                return True

            path = self._plan()

            if path is None or len(path) < 2:
                no_path_streak += 1
                print(f"No path found from current position (streak={no_path_streak}); rescanning.")
                if no_path_streak >= NO_PATH_RETRY_LIMIT:
                    print("Stuck for several rescans -- backing up for a new vantage point.")
                    self._back_up(RECOVERY_BACKUP_CM)
                    no_path_streak = 0
                iterations += 1
                continue
            no_path_streak = 0

            waypoint_indices = list(range(STEP_SIZE_CM, len(path), STEP_SIZE_CM)) or [len(path) - 1]
            for idx in waypoint_indices[:FOLLOW_STEPS_BEFORE_RESCAN]:
                self._wait_for_person_to_clear()
                self._handle_stop_sign_if_present()
                if self._reached_goal():
                    print("Goal reached.")
                    self.stop()
                    return True

                wx, wy = self.map.index_to_world(*lookahead_cell(path, idx))

                if abs(self._bearing_error_deg(wx, wy)) > BEHIND_WAYPOINT_DEG:
                    print("Next waypoint is behind the car -- backing up, then replanning.")
                    self.stop()
                    behind_streak += 1
                    if behind_streak >= BEHIND_STREAK_LIMIT:
                        print("Still boxed in -- backing up further.")
                        self._back_up(RECOVERY_BACKUP_CM)
                        behind_streak = 0
                    else:
                        self._back_up(STEP_SIZE_CM)
                    iterations += 1
                    break

                if not self._safety_clear_ahead((0, self._desired_steer(wx, wy))):
                    safety_streak += 1
                    print(f"Something's close ahead (streak={safety_streak}) -- aborting plan.")
                    self.stop()
                    if safety_streak >= SAFETY_ABORT_LIMIT:
                        print("Blocked -- evading.")
                        self._evade()
                        safety_streak = 0
                    iterations += 1
                    break
                safety_streak = behind_streak = 0

                self._drive_toward(wx, wy, hop_cm=STEP_SIZE_CM)
                iterations += 1

        print("Gave up after max iterations without reaching the goal.")
        self.stop()
        return False

    def error_detection(self):
        print("Car starting...")
        try:
            self.drive_to()
        except KeyboardInterrupt:
            print("\nStopping PiCar-X...")
        finally:
            self.stop()
            self.object_detection.close()


def parse_args():
    parser = argparse.ArgumentParser(description="PiCar-X self-driving demo")
    parser.add_argument("--goal", type=float, nargs=2, metavar=("X", "Y"), default=DEFAULT_GOAL,
                        help="destination (x, y) in cm, relative to the start point")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    Car(Picarx(), target=tuple(args.goal)).error_detection()