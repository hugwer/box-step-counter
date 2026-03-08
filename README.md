# Box Step-Up Counter

A real-time rep counter for box step-up training, using your webcam and MediaPipe pose estimation to track reps, height climbed, and pace.

![Python](https://img.shields.io/badge/python-3.12%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green)

## Features

- **Automatic rep counting** — detects each step-up using shoulder position via MediaPipe pose landmarks
- **Two-phase calibration** — measures your ground and on-box shoulder height for accurate, person- and box-specific thresholds
- **Height climbed tracking** — calculates total vertical distance based on your box height
- **Pace (m/hr)** — rolling speed metric
- **Left/Right foot indicator** — alternates every N reps so you remember to switch legs
- **Camera selection** — detects all connected cameras and shows a live preview to pick the right one
- **Hands-up gesture control** — raise both hands to start or pause the session (no keyboard needed mid-workout)
- **Goal setting** — set a height goal (meters) or time goal (minutes)
- **Ping sound** — audio cue every N reps to prompt a leg switch

## Requirements

- Python 3.12+
- macOS (tested on Apple Silicon). Linux should work; Windows is untested.
- A webcam with a clear side or front view of your full body

## Installation

This project uses [uv](https://github.com/astral-sh/uv) for dependency management.

```bash
# Install uv if you don't have it
curl -Ls https://astral.sh/uv/install.sh | sh

# Clone the repo
git clone https://github.com/hugowerner/box-step-counter.git
cd box-step-counter

# Install dependencies and run
uv run main.py
```

Or with pip:

```bash
pip install mediapipe numpy opencv-python pyside6
python main.py
```

## Usage

### 1. Setup screen

- Select your camera from the dropdown (live preview shown)
- Set your box height (saved automatically for next time)
- Choose a goal: height in meters or a timed session
- Set how often (every N reps) you want a ping and leg-switch prompt

### 2. Ground calibration

Stand on the **ground** in front of the camera. Raise **one hand** and hold it up for ~0.5 seconds. Lower your hand — the app will sample 30 frames to record your ground shoulder position.

### 3. Box calibration

Step **onto the box**. Raise **one hand** and hold it up for ~0.5 seconds. Lower your hand — the app samples your on-box shoulder position. Thresholds are now calibrated to your exact height and box.

### 4. Start

Raise **both hands** and hold for ~0.7 seconds to start the session. The same gesture pauses/resumes mid-workout.

### 5. Left/Right indicator

At the bottom of the metrics panel, LEFT and RIGHT boxes alternate (highlighted in green) every `ping_every` reps, prompting you to switch your leading leg.

## Camera placement

Position the camera so your **full body is visible** — head to feet — from the side or a slight angle. The detector tracks shoulder Y-position, so a clear vertical range between ground and box is important.

## Project structure

```
main.py              Entry point
config.py            Constants, enums, and data classes
camera_worker.py     QThread: camera capture, pose processing, gesture detection
pose_processor.py    MediaPipe pose landmarker wrapper
step_detector.py     State machine: CALIBRATING → GROUND → ASCENDING → ON_BOX → DESCENDING
metrics.py           Speed and height calculations
ui/
  setup_screen.py    Camera selection, workout configuration
  workout_screen.py  Live metrics display
  main_window.py     Window and screen management
pose_landmarker.task MediaPipe model file
```

## License

MIT
