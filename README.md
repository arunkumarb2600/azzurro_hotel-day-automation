# azzurro_hotel-day-automation

A simple Python agent that runs the pretend hotel for a day via the Azzurro Hotels API.

## What it does

- Polls `/status`, `/rooms`, `/bookings` and `/events?after=...`.
- Assigns suitable rooms to expected and arriving guests.
  - Room size must be at least the booked type: single < double < family.
  - Step-free / wheelchair guests are placed on floor 1.
  - Reads booking comments for extra constraints, e.g. "floor 3 or higher", "nothing above the second floor", "bigger bed".
- Keeps rooms clean: marks checkout rooms dirty and dispatches up to 2 cleaners, never entering occupied rooms.
- Answers guest messages once each.
  - Sets `escalate=true` for safety or refund requests, `false` otherwise.
  - Never promises refunds.
  - Sends the repair person when something in a room is broken.
- Handles the mid-day notice: moves guests out of affected rooms if needed, blocks those rooms from reassignment, and prioritises cleaning them before the deadline.

## Tech stack

- Python 3 standard library only: `urllib`, `json`, `re`, `time`.
- Chosen for reliability and zero dependencies: no hosting, just run it locally.

## Run

Start the practice or final day on the task page, then:

```powershell
cd C:\Users\ADMIN\OneDrive\Desktop\CBIT_Project
$env:HOTEL_KEY="your_key_here"   # optional; key is built into the script as default
python hotel_agent.py
```

Leave it running until it prints `Day finished.`
