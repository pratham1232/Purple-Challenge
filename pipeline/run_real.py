"""
Purplle Store Intelligence — Real Video Processing Pipeline
Processes actual CCTV .mp4 files, runs YOLOv8 detection + ByteTrack, and emits events.
"""

import sys
from pathlib import Path
from datetime import datetime

from pipeline.detect import PersonDetector, VideoProcessor
from pipeline.tracker import MultiObjectTracker
from pipeline.emit import EventEmitter

def process_all_videos():
    print("[START] Starting real video processing pipeline...")
    
    # Initialize components
    detector = PersonDetector(use_mock=False)
    emitter = EventEmitter(store_id="STORE_BLR_002")
    
    # Ensure output file is clean
    emitter.clear_output_file()
    
    data_dir = Path("data")
    videos = list(data_dir.glob("*.mp4"))
    
    if not videos:
        print("[ERROR] No .mp4 files found in data/ directory.")
        sys.exit(1)
        
    print(f"[INFO] Found {len(videos)} video files.")
    
    # Start time for the stream (we use a fixed start time to align with the POS data)
    stream_start_time = "2026-04-10T09:00:00Z"
    
    for video_path in videos:
        camera_id = video_path.stem.replace(" ", "_").upper()
        print(f"\n[CAMERA] Processing {camera_id} ({video_path.name})")
        
        # We need a new tracker per camera feed since they are independent views
        tracker = MultiObjectTracker()
        processor = VideoProcessor(detector, sample_every=3)
        
        # Process video frame by frame
        import cv2
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            print(f"Failed to open {video_path}")
            continue
            
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_idx = 0
        
        while True:
            ret, frame = cap.read()
            if not ret:
                break
                
            if frame_idx % processor.sample_every == 0:
                # 1. Detect
                detections = detector.detect(frame, frame_idx)
                
                # Calculate current timestamp for this frame
                current_time = processor.get_frame_timestamp(frame_idx, stream_start_time, fps)
                current_epoch = datetime.fromisoformat(current_time.replace('Z', '+00:00')).timestamp()
                
                # 2. Track
                tracker_events = tracker.update(detections, frame_idx, current_epoch)
                
                # 3. Emit
                for t_event in tracker_events:
                    emitter.emit_from_tracker_event(
                        tracker_event=t_event,
                        camera_id=camera_id,
                        timestamp=datetime.fromisoformat(current_time.replace('Z', '+00:00')),
                        zone_id=None # Defaulting to None for pure entry/exit, would be mapped by camera in full implementation
                    )
                    
            frame_idx += 1
            if frame_idx % 300 == 0:
                print(f"  Processed {frame_idx} frames...")
                
        cap.release()
        
    print("\n[DONE] Processing complete!")
    print(f"[INFO] Generated {emitter.get_event_count()} real events in {emitter.output_path}")
    print("\nNext step: Run 'python -m pipeline.ingest' to load these into the API!")

if __name__ == "__main__":
    process_all_videos()
