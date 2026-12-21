import cv2
import numpy as np
from vision.camera_capture import CameraCapture
from vision.pose_net_infer import PoseNetInferer, visualize

def main():
    try:
        # Load inference engine
        inferer = PoseNetInferer("config/pose_params.json")
        print(f"Model Path: {inferer.model_path}")
        print(f"Device: {inferer.device}")
        print(f"Input Size: {inferer.model_input_size}")

        # Start camera capture
        cap = CameraCapture("config/camera.json")

        print("Starting vision stream. Press 'q' to quit.")

        for frame in cap.stream_frames():
            # Inference
            keypoints, scores = inferer.infer(frame)

            # Visualization using the exact function from the reference
            # This will draw the skeleton and all keypoints
            frame = visualize(frame, keypoints, scores, display_mode=True)

            # Display status (correctly show number of keypoints)
            num_kpts = keypoints.shape[1] if keypoints.ndim == 2 else len(keypoints)
            cv2.putText(frame, f"Keypoints: {num_kpts}", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)

            cv2.imshow("RTMPose Stream", frame)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    except Exception as e:
        print(f"\n--- Error ---")
        import traceback
        traceback.print_exc()
    finally:
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
