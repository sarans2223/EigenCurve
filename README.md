# VoiceShield - AI Voice Scam Detector for Live Calls

## Problem Statement
AI tools can now copy a person's voice from a short recording. Scammers use
such cloned voices to call people while pretending to be a family member,
friend, boss or bank officer, and ask for urgent money or an OTP. The person
receiving the call hears a familiar voice and has little time to check it.
Elderly people and users who are not familiar with AI are especially at risk.
Ordinary calls give no warning that a voice may be artificial, so a way to
check the voice while the call is still going on is needed.

## Description
VoiceShield is a web application and Chrome extension, now under development,
that checks the caller's voice during a WhatsApp Web call on a laptop. The
audio of the WhatsApp tab is sent in small pieces to a Python server. The
server runs three checks: whether the voice sounds AI-generated, whether it
matches the enrolled voice of the person the caller claims to be, and whether
the words suggest a scam. The results are shown as a Green (seems safe),
Yellow (be careful) or Red (possible AI voice) warning with the reason.
VoiceShield is a warning aid and cannot guarantee that a call is safe.

## Key Features
- Live checking of the caller's voice from a WhatsApp Web call
- AI-generated (cloned) voice detection using a pretrained model
- Voice match against people who have enrolled their voice with consent
- Scam phrase detection in English and Tamil, such as OTP and urgent money
- Green, Yellow and Red warning with scores, reason and timeline
- Upload of a saved audio clip for checking without a live call
- Chrome extension that shows the warning in a side panel

## Technologies Used
- Languages: Python, JavaScript, HTML, CSS
- Backend: FastAPI, WebSocket
- Audio capture: getDisplayMedia, Web Audio API, AudioWorklet
- Extension: Chrome Manifest V3, tabCapture, offscreen document, side panel
- Libraries: PyTorch, Transformers, SpeechBrain, faster-whisper
- Models: wav2vec 2.0 (fake voice), ECAPA-TDNN (voice match),
  Whisper (speech to text)
- Database: none; live call audio is kept in memory only

## Tools Used
- Google Antigravity (IDE)
- Git and GitHub
- Google Chrome and Chrome Developer Tools
- WhatsApp Web
- FFmpeg

## Team Members
| Name     | Roll Number | Role                                |
|----------|-------------|-------------------------------------|
| Member 1 | 7376252IT363   | Web page                            |
| Member 2 | 7376252IT221   | Audio capture and Chrome extension  |
| Member 3 | 7376252IT329  | Team lead, backend server           |
| Member 4 | 7376252IT117   | Fake voice detection                |
| Member 5 | 7376252IT319   | Voice match and scam word detection |
| Member 6 | 7376252IT142   | Data, testing and documentation     |

## How to Run
To be added
