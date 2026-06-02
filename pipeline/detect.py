"""
Purplle Store Intelligence — Detection Pipeline
YOLOv8 person detection with configurable model and confidence threshold.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# Default detection settings
DEFAULT_MODEL = "yolov8n.pt"
DEFAULT_CONFIDENCE = 0.4
PERSON_CLASS_ID = 0  # COCO class ID for 'person'


@dataclass
class Detection:
    """Single person detection in a frame."""
    bbox: Tuple[float, float, float, float]  # x1, y1, x2, y2 (pixel coords)
    confidence: float
    class_id: int = PERSON_CLASS_ID
    track_id: Optional[int] = None
    frame_idx: int = 0

    @property
    def centroid(self) -> Tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2, (y1 + y2) / 2)

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def area(self) -> float:
        return self.width * self.height

    def upper_body_crop_coords(self) -> Tuple[int, int, int, int]:
        """Return coordinates for the upper 40% of the bounding box (for staff detection)."""
        x1, y1, x2, y2 = self.bbox
        upper_y2 = y1 + (y2 - y1) * 0.4
        return (int(x1), int(y1), int(x2), int(upper_y2))

    def iou(self, other: 'Detection') -> float:
        """Compute IoU between this detection and another."""
        x1 = max(self.bbox[0], other.bbox[0])
        y1 = max(self.bbox[1], other.bbox[1])
        x2 = min(self.bbox[2], other.bbox[2])
        y2 = min(self.bbox[3], other.bbox[3])
        
        intersection = max(0, x2 - x1) * max(0, y2 - y1)
        union = self.area + other.area - intersection
        
        return intersection / union if union > 0 else 0.0


class PersonDetector:
    """
    YOLOv8-based person detector.
    
    Uses the ultralytics library to detect persons in video frames.
    Supports both real model inference and a mock mode for testing.
    """

    def __init__(
        self,
        model_path: str = DEFAULT_MODEL,
        confidence_threshold: float = DEFAULT_CONFIDENCE,
        device: str = "cpu",
        use_mock: bool = False,
    ):
        self.model_path = model_path
        self.confidence_threshold = confidence_threshold
        self.device = device
        self.use_mock = use_mock
        self.model = None

        if not use_mock:
            self._load_model()

    def _load_model(self):
        """Load the YOLOv8 model."""
        try:
            from ultralytics import YOLO
            self.model = YOLO(self.model_path)
            logger.info(f"Loaded YOLOv8 model: {self.model_path}")
        except ImportError:
            logger.warning(
                "ultralytics not installed. Falling back to mock mode. "
                "Install with: pip install ultralytics"
            )
            self.use_mock = True
        except Exception as e:
            logger.warning(f"Failed to load model {self.model_path}: {e}. Using mock mode.")
            self.use_mock = True

    def detect(self, frame: np.ndarray, frame_idx: int = 0) -> List[Detection]:
        """
        Detect persons in a single frame.
        
        Args:
            frame: BGR image as numpy array (H, W, 3)
            frame_idx: Frame index for tracking
            
        Returns:
            List of Detection objects for all persons found
        """
        if self.use_mock:
            return self._mock_detect(frame, frame_idx)

        results = self.model(
            frame,
            conf=self.confidence_threshold,
            classes=[PERSON_CLASS_ID],
            device=self.device,
            verbose=False,
        )

        detections = []
        for result in results:
            if result.boxes is None:
                continue
            for box in result.boxes:
                conf = float(box.conf[0])
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                detections.append(Detection(
                    bbox=(x1, y1, x2, y2),
                    confidence=conf,
                    class_id=PERSON_CLASS_ID,
                    frame_idx=frame_idx,
                ))

        # Also emit low-confidence detections (below threshold) with actual scores
        if self.confidence_threshold > 0.1:
            low_conf_results = self.model(
                frame,
                conf=0.1,
                classes=[PERSON_CLASS_ID],
                device=self.device,
                verbose=False,
            )
            for result in low_conf_results:
                if result.boxes is None:
                    continue
                for box in result.boxes:
                    conf = float(box.conf[0])
                    if conf < self.confidence_threshold:
                        x1, y1, x2, y2 = box.xyxy[0].tolist()
                        detections.append(Detection(
                            bbox=(x1, y1, x2, y2),
                            confidence=conf,
                            class_id=PERSON_CLASS_ID,
                            frame_idx=frame_idx,
                        ))

        logger.debug(f"Frame {frame_idx}: {len(detections)} person(s) detected")
        return detections

    def _mock_detect(self, frame: np.ndarray, frame_idx: int) -> List[Detection]:
        """Generate mock detections for testing without a real model."""
        h, w = frame.shape[:2]
        rng = np.random.RandomState(frame_idx)
        n_persons = rng.randint(1, 6)
        
        detections = []
        for i in range(n_persons):
            cx = rng.uniform(0.15, 0.85) * w
            cy = rng.uniform(0.15, 0.85) * h
            bw = rng.uniform(40, 100)
            bh = rng.uniform(80, 200)
            conf = rng.uniform(0.3, 0.98)
            
            detections.append(Detection(
                bbox=(cx - bw/2, cy - bh/2, cx + bw/2, cy + bh/2),
                confidence=conf,
                class_id=PERSON_CLASS_ID,
                frame_idx=frame_idx,
            ))
        
        return detections


class VideoProcessor:
    """
    Process video files frame-by-frame for person detection.
    Supports frame sampling (e.g., every 3rd frame for 15fps effective rate).
    """

    def __init__(
        self,
        detector: PersonDetector,
        sample_every: int = 3,
        target_fps: float = 15.0,
    ):
        self.detector = detector
        self.sample_every = sample_every
        self.target_fps = target_fps

    def process_video(self, video_path: str) -> List[List[Detection]]:
        """
        Process a video file and return detections for each sampled frame.
        
        Args:
            video_path: Path to video file
            
        Returns:
            List of detection lists, one per sampled frame
        """
        import cv2

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Cannot open video: {video_path}")

        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        logger.info(
            f"Processing {video_path}: {total_frames} frames at {fps:.1f}fps, "
            f"sampling every {self.sample_every} frame(s)"
        )

        all_detections = []
        frame_idx = 0

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % self.sample_every == 0:
                detections = self.detector.detect(frame, frame_idx)
                all_detections.append(detections)

            frame_idx += 1

        cap.release()
        logger.info(f"Processed {frame_idx} frames, {len(all_detections)} sampled")
        return all_detections

    def get_frame_timestamp(self, frame_idx: int, clip_start_time: str, fps: float = 30.0) -> str:
        """Convert frame index to ISO-8601 timestamp."""
        from datetime import datetime, timedelta
        
        start = datetime.fromisoformat(clip_start_time.replace('Z', '+00:00'))
        offset = timedelta(seconds=frame_idx / fps)
        return (start + offset).strftime('%Y-%m-%dT%H:%M:%SZ')
