import cv2
import json
import numpy as np
from typing import Generator

def load_config(config_path: str) -> dict:
    with open(config_path, 'r') as f:
        return json.load(f)

class CameraCapture:
    def __init__(self, config_path: str):
        self.config = load_config(config_path)
        self.camera_index = self.config.get("camera_index", 0)
        self.cap = cv2.VideoCapture(self.camera_index)
        if not self.cap.isOpened():
            raise ValueError(f"Could not open camera with index {self.camera_index}")

    def stream_frames(self) -> Generator[np.ndarray, None, None]:
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            yield frame

    def release(self):
        if self.cap.isOpened():
            self.cap.release()

if __name__ == "__main__":
    # Simple test
    cap = CameraCapture("config/camera.json")
    try:
        for frame in cap.stream_frames():
            cv2.imshow("Camera Stream", frame)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
