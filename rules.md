PROJECT
VoiceShield detects AI-made voices, voice mismatch and scam words in
tab audio (WhatsApp Web) or an uploaded clip. Python 3.10/3.11,
FastAPI, plain HTML/CSS/JS with ES modules. Chrome only. No React, no
database, no training. Audio stays in memory. Server runs on localhost.

FOLDERS AND OWNERS
web/index.html style.css app.js                 Member 1
web/capture.js collector.js, extension/         Member 2
server/main.py buffer.py fusion.py config.py
requirements.txt .gitignore                     Member 3
models/fake.py                                  Member 4
models/speaker.py scam.py scam_phrases.txt
scripts/download_models.py enroll.py            Member 5
tests/ demo/ docs/ README.md                    Member 6
Edit only your own files.

SERVER
http://localhost:8000 serves the web folder.
WebSocket /ws
  text message (optional, first): {"name":"Priya"}
  binary messages: 16 kHz mono 16-bit little-endian PCM,
  1 second each (32000 bytes)
POST /analyze : multipart "file", optional field "name"
GET /speakers : JSON list of enrolled names
Reply for /ws and /analyze:
{"time":4.0,"fake":0.12,"mismatch":null,"scam":null,
 "state":"green","reason":"...","text":"","simulated":false}
state: listening, green, yellow, red, unavailable

PYTHON INTERFACES
audio = numpy float32, 16 kHz mono, -1 to 1
fake.fake_score(audio) -> float          (1 = fake)
speaker.mismatch_score(audio, name) -> float or None
speaker.list_speakers() -> list of str
scam.scam_score(audio) -> (float, str)   (score, heard text)
Scores are 0 (no worry) to 1 (big worry). Raise an error on failure.

JAVASCRIPT INTERFACE
web/capture.js exports startCapture(onResult, onError, name) and
stopCapture().

RESULT RULES
THRESHOLD=0.5  MISMATCH_THRESHOLD=0.7  SCAM_THRESHOLD=0.5
Priority: unavailable, listening, red, yellow, green.
unavailable: fake check cannot run.
listening: less than 4 seconds of speech.
red: fake >= THRESHOLD in the last 3 checks. Stays until 3 low
     checks in a row or Stop.
yellow: latest fake high, or scam high, or mismatch high.
green: otherwise.
Uploaded clip: red if 3 windows in a row are high (or all windows if
fewer than 3).
A failed voice match or scam check returns null and the reason says
it is unavailable. A dummy score sets simulated=true. Never show a
made-up score as real. Never show green on an error.