import json
import os
import re
import time
import urllib.request
import urllib.error
from datetime import datetime

BASE = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
KEY = os.environ.get("HOTEL_KEY", "hotel_t463YZ-VsK6BqnjMv-k0Gg8g")
HEADERS = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}

# Room map: number -> (floor, type)
ROOMS = {}
for floor in range(1, 5):
    for n in range(1, 6):
        num = floor * 100 + n
        rtype = "single" if n in (1, 2) else "double" if n in (3, 4) else "family"
        ROOMS[num] = {"room": num, "floor": floor, "type": rtype}

SIZE = {"single": 1, "double": 2, "family": 3}


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class Api:
    def __init__(self):
        self.last = 0.0

    def call(self, method, path, body=None, retries=5):
        url = BASE + path
        data = json.dumps(body).encode() if body is not None else None
        for i in range(retries):
            # rate limit: 5/sec
            wait = self.last + 0.22 - time.time()
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            req = urllib.request.Request(url, data=data, headers=HEADERS, method=method)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    text = r.read().decode()
                    return json.loads(text) if text else {}
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                try:
                    payload = json.loads(text)
                except Exception:
                    payload = {"error": text}
                # retry on server errors / flaky system
                if e.code >= 500:
                    log(f"{method} {path} -> {e.code} {payload} (retry {i+1})")
                    time.sleep(1.0 * (i + 1))
                    continue
                return payload
            except Exception as e:
                log(f"{method} {path} exception: {e} (retry {i+1})")
                time.sleep(1.0 * (i + 1))
        return {"error": "request_failed"}

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body):
        return self.call("POST", path, body)


api = Api()


def parse_hhmm(s):
    if not s:
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})$", s.strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def parse_arrival(s):
    if not s:
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})\s*(am|pm)?$", str(s).strip().lower())
    if not m:
        return None
    h, mm, ap = int(m.group(1)), int(m.group(2)), m.group(3)
    if ap:
        if ap == "am":
            h = 0 if h == 12 else h
        else:
            h = 12 if h == 12 else h + 12
        return h * 60 + mm
    # no am/pm -> treat as 24h (hotel uses 06:00-22:00)
    return h * 60 + mm


def needs_bigger(comment):
    c = (comment or "").lower()
    keys = [
        "bigger bed", "bigger room", "larger room", "larger bed",
        "sister is joining", "brother is joining", "friend is joining",
        "partner is joining", "joining me", "two of us", "extra person",
        "need a double", "need a bigger",
    ]
    return any(k in c for k in keys)


def needs_floor1(comment, step_free):
    if step_free:
        return True
    c = (comment or "").lower()
    return any(k in c for k in [
        "wheelchair", "step-free", "step free", "can't climb", "cannot climb",
        "cannot use stairs", "no stairs", "mobility",
    ])


def needs_high_floor(comment):
    c = (comment or "").lower()
    return any(k in c for k in ["floor 3 or higher", "floor 3 or above", "3rd floor or higher", "higher floor"])


def needs_low_floor(comment):
    c = (comment or "").lower()
    return any(k in c for k in [
        "nothing above the second floor", "not above the second floor",
        "below the third floor", "scared of heights", "afraid of heights", "fear of heights",
    ])


def min_room_rank(booking):
    base = SIZE.get(booking.get("room_type", "single"), 1)
    if needs_bigger(booking.get("comment")):
        base = max(base, SIZE.get(booking.get("room_type", "single"), 1) + 1)
    # if children and single, bump to double
    children = int(booking.get("children") or 0)
    if children > 0 and base < 2:
        base = 2
    return min(base, 3)


def room_fits(room_num, booking):
    r = ROOMS[room_num]
    btype = booking.get("room_type", "single")
    if SIZE[r["type"]] < SIZE.get(btype, 1):
        return False
    if SIZE[r["type"]] < min_room_rank(booking):
        return False
    comment = booking.get("comment") or ""
    if needs_floor1(comment, booking.get("step_free")) and r["floor"] != 1:
        return False
    if needs_high_floor(comment) and r["floor"] < 3:
        return False
    if needs_low_floor(comment) and r["floor"] > 2:
        return False
    return True


def classify_topics(text):
    t = (text or "").lower()
    topics = []
    def has(*ws): return any(w in t for w in ws)

    if has("noise", "noisy", "loud", "shouting", "music"):
        topics.append("noise")
    if has("late", "delayed", "after midnight", "arriving late"):
        topics.append("late_arrival")
    if has("early check", "early check-in", "early checkin", "arrive early"):
        topics.append("early_checkin")
    if has("refund", "money back", "compensation", "reimburse", "chargeback", "charge back"):
        topics.append("refund")
    if has("lost", "left behind", "forgot", "missing", "lost property"):
        topics.append("lost_property")
    if has("fire", "smoke", "burning smell", "gas leak", "gas smell", "danger", "hurt", "injured",
           "injury", "blood", "attack", "threat", "unsafe", "emergency", "carbon monoxide", "locked in", "stuck in"):
        topics.append("safety")
    if has("broken", "not working", "doesn't work", "does not work", "leak", "leaking", "no hot water",
           "cold water", "no water", "air con", "aircon", "ac stopped", "heating", "toilet", "shower",
           "door lock", "tv ", "wifi not working", "smell", "dirty", "stain", "pest", "bug", "cockroach"):
        topics.append("room_problem")
    if "room_problem" not in topics and has("room") and has("problem", "issue", "fix", "repair"):
        topics.append("room_problem")
    if has("?", "what time", "when", "where", "how", "can you", "could you", "is there", "do you", "will someone"):
        if "question" not in topics:
            topics.append("question")
    if not topics:
        topics.append("question")
    # dedupe
    out = []
    for x in topics:
        if x not in out:
            out.append(x)
    return out


def needs_repair(text, topics):
    t = (text or "").lower()
    if "room_problem" not in topics and "safety" not in topics:
        return False
    return any(w in t for w in [
        "broken", "not working", "doesn't work", "does not work", "leak", "leaking",
        "no hot water", "no water", "cold water", "air con", "aircon", "ac stopped",
        "heating", "toilet", "shower", "door lock", "stuck", "burning smell", "socket",
        "smell of gas", "gas leak"
    ])


def make_reply(text, topics, booking):
    name = ((booking or {}).get("guest") or "there").split()[0]
    t = (text or "").lower()
    parts = []

    if "safety" in topics:
        parts.append(f"Thank you for letting us know, {name}. I'm very sorry about this and your safety is our priority.")
        parts.append("Please move to a safe area right away, and if there is immediate danger, smoke, or fire, contact local emergency services.")
        parts.append("I am alerting our team now so we can assist you urgently.")
    else:
        parts.append(f"Thank you for your message, {name}.")

    if "room_problem" in topics:
        if "no hot water" in t or "cold water" in t:
            parts.append("I'm sorry about the hot water issue. I've reported this to our maintenance team and they will attend as soon as possible.")
        elif "leak" in t:
            parts.append("I'm sorry about the leak. I've reported this to our maintenance team and they will attend as soon as possible.")
        elif "shower" in t:
            parts.append("I'm sorry about the shower issue. I've reported this to our maintenance team and they will attend as soon as possible.")
        elif "air" in t and ("con" in t or "ac" in t or "hot" in t):
            parts.append("I'm sorry the air conditioning is not working. I've reported this to our maintenance team and they will attend as soon as possible.")
        elif "burning" in t or "socket" in t:
            parts.append("I've reported this to our maintenance team to inspect and make it safe as soon as possible.")
        else:
            parts.append("I'm sorry for the inconvenience. I've reported this to our maintenance team so it can be looked into as soon as possible.")

    if "noise" in topics and "room_problem" not in topics:
        parts.append("I'm sorry about the noise. We'll look into this right away and speak with those involved to reduce the disturbance.")

    if "late_arrival" in topics:
        parts.append("Thank you for letting us know about your late arrival. We'll note this on your booking so our team is aware and ready to welcome you.")

    if "early_checkin" in topics:
        parts.append("We'll do our best to have a room ready as early as possible. If it isn't ready on arrival, we can store your luggage until check-in.")

    if "lost_property" in topics:
        parts.append("I'm sorry to hear that. We'll check with our team and lost-and-found and let you know if the item is found.")

    if "refund" in topics:
        parts.append("I understand your concern. I can't approve a refund myself, but I'm escalating this to a manager for review and follow-up.")

    # common questions
    if "breakfast" in t and any(w in t for w in ["time", "when", "finish", "end", "start", "served"]):
        parts.append("Breakfast is served from 7:00 AM to 10:00 AM.")
    if "parking" in t:
        parts.append("There is public parking available near the hotel, and our front desk can confirm the closest option and current rates on arrival.")
    if ("check out" in t or "checkout" in t) and any(w in t for w in ["time", "when"]):
        parts.append("Check-out is by 11:00 AM.")
    if "wifi" in t and "password" in t:
        parts.append("Wi-Fi details are available at reception and in your room information card.")

    if len(parts) == 1:
        parts.append("I'll be happy to help with anything else you need.")

    reply = " ".join(parts)
    return reply[:900]


def fetch_all_bookings():
    out = {}
    page = 1
    pages = 1
    while page <= pages:
        r = api.get(f"/bookings?page={page}")
        if not isinstance(r, dict) or r.get("error"):
            log(f"bookings page {page} error: {r}")
            break
        pages = int(r.get("pages") or 1)
        for b in r.get("bookings", []):
            if b.get("booking_id"):
                out[b["booking_id"]] = b
        page += 1
    return out


def fetch_rooms():
    r = api.get("/rooms")
    if not isinstance(r, dict) or r.get("error"):
        return None, (r.get("hotel_time") if isinstance(r, dict) else None)
    rooms = {int(x["room"]): x for x in r.get("rooms", [])}
    return rooms, r.get("hotel_time")


def main():
    log("Hotel agent started")
    next_event = 0
    bookings = {}
    rooms_state = {}
    hotel_time = None

    replied = set()
    repair_busy = False
    pending_repairs = []
    pending_cleans = []
    blocked_rooms = set()  # rooms that must stay empty (notice)
    notices_seen = []
    seen_event_ids = set()

    last_rooms = 0
    last_bookings = 0
    last_status = 0

    def refresh_rooms(force=False):
        nonlocal rooms_state, hotel_time, last_rooms
        if not force and time.time() - last_rooms < 5:
            return
        rs, ht = fetch_rooms()
        if rs:
            rooms_state = rs
            if ht:
                hotel_time = ht
            last_rooms = time.time()

    def refresh_bookings(force=False):
        nonlocal bookings, last_bookings
        if not force and time.time() - last_bookings < 20:
            return
        bs = fetch_all_bookings()
        if bs:
            bookings.update(bs)
            last_bookings = time.time()
            log(f"bookings loaded: {len(bookings)}")

    def room_free_clean(room_num, for_bid=None):
        rs = rooms_state.get(room_num, {})
        if not rs.get("clean") or rs.get("cleaner_inside"):
            return False
        occ = rs.get("occupied_by")
        if occ and occ != for_bid:
            ob = bookings.get(occ)
            if not ob or ob.get("status") == "in_house":
                return False
        return True

    def choose_room(booking, reserved):
        bid = booking.get("booking_id")
        best = None
        best_score = None
        for rn, r in ROOMS.items():
            if rn in reserved or rn in blocked_rooms:
                continue
            if not room_fits(rn, booking):
                continue
            if not room_free_clean(rn, for_bid=bid):
                continue
            score = 0
            score += (SIZE[r["type"]] - min_room_rank(booking)) * 20
            score += (SIZE[r["type"]] - SIZE.get(booking.get("room_type", "single"), 1)) * 5
            needs_f1 = needs_floor1(booking.get("comment") or "", booking.get("step_free"))
            if not needs_f1 and r["floor"] == 1:
                score += 15
            if not needs_high_floor(booking.get("comment") or ""):
                score += r["floor"]
            rs = rooms_state.get(rn, {})
            if rs.get("occupied_by") is None:
                score -= 3
            if best_score is None or score < best_score:
                best_score = score
                best = rn
        return best

    def ensure_assignment(bid, reason=""):
        b = bookings.get(bid)
        if not b:
            return
        status = b.get("status")
        if status not in ("expected", "arrived", "in_house"):
            return
        cur = int(b["room"]) if b.get("room") else None

        # if in_house already placed and suitable, leave it (don't move without good reason)
        if status == "in_house" and cur:
            rs = rooms_state.get(cur, {})
            if rs.get("occupied_by") == bid and room_fits(cur, b) and cur not in blocked_rooms:
                return
            if cur in blocked_rooms:
                pass  # must move
            elif rs.get("occupied_by") == bid and room_fits(cur, b):
                return
            else:
                log(f"in_house {bid} in unsuitable/mismatched room {cur}")
                if rs.get("occupied_by") == bid and room_fits(cur, b):
                    return

        # if expected/arrived and already has a suitable free/clean room, keep it
        if status in ("expected", "arrived") and cur:
            if cur not in blocked_rooms and room_fits(cur, b) and room_free_clean(cur, for_bid=bid):
                return
            b["room"] = None
            cur = None

        if status == "in_house" and cur and cur not in blocked_rooms and room_fits(cur, b):
            # blocked case handled above; this is fallback keep
            return

        reserved = set(blocked_rooms)
        for oid, ob in bookings.items():
            if oid == bid:
                continue
            if ob.get("status") in ("expected", "arrived", "in_house") and ob.get("room"):
                reserved.add(int(ob["room"]))

        rn = choose_room(b, reserved)
        if not rn:
            rn = choose_room(b, set(blocked_rooms))
        if not rn:
            log(f"NO ROOM for {bid} {b.get('guest')} type={b.get('room_type')} step_free={b.get('step_free')} comment={b.get('comment')!r} status={status} ({reason})")
            return
        if rn == cur:
            return
        # final safety check
        rs_now = rooms_state.get(rn, {})
        occ_now = rs_now.get("occupied_by")
        if occ_now and occ_now != bid:
            ob_now = bookings.get(occ_now)
            if not ob_now or ob_now.get("status") == "in_house":
                log(f"Skip assign {bid} -> {rn}, room occupied by {occ_now}")
                refresh_rooms(force=True)
                return
        if not rs_now.get("clean"):
            log(f"Skip assign {bid} -> {rn}, room not clean")
            return
        log(f"ASSIGN {bid} {b.get('guest')} ({b.get('room_type')} step_free={b.get('step_free')} comment={b.get('comment')!r}) -> {rn} ({ROOMS[rn]['type']} f{ROOMS[rn]['floor']}) [{reason}]")
        resp = api.post("/assign", {"booking_id": bid, "room": rn})
        if isinstance(resp, dict) and resp.get("error"):
            log(f"assign failed: {resp}")
            refresh_rooms(force=True)
            rn2 = choose_room(b, reserved)
            if rn2 and rn2 != rn:
                resp2 = api.post("/assign", {"booking_id": bid, "room": rn2})
                if not (isinstance(resp2, dict) and resp2.get("error")):
                    b["room"] = rn2
                    return
            return
        b["room"] = rn
        rs = rooms_state.get(rn)
        if rs and status == "in_house":
            rs["occupied_by"] = bid

    def assign_all(reason="periodic"):
        def key(b):
            st = b.get("status")
            p0 = 0 if (st == "arrived" and not b.get("room")) else 1 if (st == "in_house" and not b.get("room")) else 2
            p1 = 0 if needs_floor1(b.get("comment") or "", b.get("step_free")) else 1
            p2 = parse_arrival(b.get("arrival_time")) or 9999
            return (p0, p1, p2)
        items = [b for b in bookings.values() if b.get("status") in ("expected", "arrived", "in_house")]
        items.sort(key=key)
        for b in items:
            bid = b.get("booking_id")
            if b.get("status") == "in_house" and b.get("room"):
                rn = int(b["room"])
                if rn in blocked_rooms:
                    ensure_assignment(bid, reason="blocked-room")
                continue
            if not b.get("room"):
                ensure_assignment(bid, reason=reason)
            else:
                ensure_assignment(bid, reason=reason)

    def process_cleaning():
        for rn, rs in rooms_state.items():
            if rs.get("clean") or rs.get("cleaner_inside"):
                continue
            occ = rs.get("occupied_by")
            if occ:
                ob = bookings.get(occ)
                if ob and ob.get("status") == "in_house":
                    continue
                # occupied but not in_house per our records - be safe, skip if rooms_state says occupied
                if rs.get("occupied_by"):
                    continue
            if rn not in pending_cleans:
                pending_cleans.append(rn)
        dedup = []
        seen = set()
        # prioritize blocked rooms first (notice deadlines)
        ordered = sorted(pending_cleans, key=lambda x: (0 if x in blocked_rooms else 1, x))
        for rn in ordered:
            if rn in seen:
                continue
            seen.add(rn)
            rs = rooms_state.get(rn, {})
            if rs.get("clean") or rs.get("cleaner_inside"):
                continue
            occ = rs.get("occupied_by")
            if occ:
                # don't clean occupied rooms
                continue
            dedup.append(rn)
        pending_cleans[:] = dedup

        active = sum(1 for rs in rooms_state.values() if rs.get("cleaner_inside"))
        available = max(0, 2 - active)
        for rn in list(pending_cleans):
            if available <= 0:
                break
            rs = rooms_state.get(rn, {})
            if not rs or rs.get("clean") or rs.get("cleaner_inside"):
                if rn in pending_cleans:
                    pending_cleans.remove(rn)
                continue
            occ = rs.get("occupied_by")
            if occ:
                continue
            log(f"CLEAN -> room {rn}")
            resp = api.post("/clean", {"room": rn})
            if isinstance(resp, dict) and resp.get("error"):
                log(f"clean failed {rn}: {resp}")
                # if occupied, don't retry
                err = str(resp.get("error", "")).lower()
                if "occupied" in err:
                    if rn in pending_cleans:
                        pending_cleans.remove(rn)
                continue
            rs["cleaner_inside"] = True
            if rn in pending_cleans:
                pending_cleans.remove(rn)
            available -= 1

    def process_repairs():
        nonlocal repair_busy
        if repair_busy:
            return
        while pending_repairs:
            rn = pending_repairs.pop(0)
            log(f"REPAIR -> room {rn}")
            resp = api.post("/repair", {"room": rn})
            if isinstance(resp, dict) and resp.get("error"):
                err = str(resp.get("error", "")).lower()
                log(f"repair failed {rn}: {resp}")
                if "already" in err or "in progress" in err or "busy" in err:
                    repair_busy = True
                    return
                continue
            repair_busy = True
            return


    def handle_notice(text):
        notices_seen.append({"time": hotel_time, "text": text})
        log(f"*** NOTICE *** {text}")
        tl = (text or "").lower()
        mentioned = [int(m.group(1)) for m in re.finditer(r"\broom\s*(\d{3})\b", text or "", re.IGNORECASE)]

        must_empty = any(w in tl for w in [
            "must be empty", "must be vacated", "move guest", "need to be moved",
            "needs to be moved", "evacuate", "stay that way", "guests in those rooms need to be moved",
            "move the guest", "relocate", "clear the room", "clear rooms", "empty and clean",
        ])
        out_of_order = any(w in tl for w in [
            "out of order", "unavailable", "do not use", "cannot be used", "can't be used",
            "closed for maintenance", "out of service", "not available",
        ])
        # If notice mentions specific rooms with a deadline/time instruction, treat as must-empty
        if mentioned and not must_empty and not out_of_order:
            if any(w in tl for w in ["by ", "before ", "deadline", "until", "ready", "empty", "clean"]):
                must_empty = True

        if must_empty or out_of_order:
            for rn in mentioned:
                blocked_rooms.add(rn)
                log(f"Room {rn} BLOCKED by notice")

        if must_empty:
            refresh_rooms(force=True)
            # move in-house/arrived guests out of those rooms
            for rn in mentioned:
                rs = rooms_state.get(rn, {})
                occ = rs.get("occupied_by")
                if occ:
                    b = bookings.get(occ)
                    if b and b.get("status") in ("in_house", "arrived"):
                        log(f"Moving {occ} ({b.get('guest')}) out of room {rn} due to notice")
                        b["room"] = None
                        ensure_assignment(occ, reason="notice-must-move")
                        # if it somehow got same room, force different
                        if int(b.get("room") or 0) == rn:
                            b["room"] = None
                            reserved = set(blocked_rooms)
                            for oid, ob in bookings.items():
                                if oid != occ and ob.get("status") in ("expected", "arrived", "in_house") and ob.get("room"):
                                    reserved.add(int(ob["room"]))
                            alt = choose_room(b, reserved)
                            if not alt:
                                alt = choose_room(b, set(blocked_rooms))
                            if alt and alt != rn:
                                r2 = api.post("/assign", {"booking_id": occ, "room": alt})
                                if not (isinstance(r2, dict) and r2.get("error")):
                                    b["room"] = alt
                                    log(f"Moved {occ} to {alt}")
                                else:
                                    log(f"Move failed {occ} -> {alt}: {r2}")
            # clear any future assignments to blocked rooms
            for bid, b in list(bookings.items()):
                if b.get("status") in ("expected", "arrived") and int(b.get("room") or 0) in blocked_rooms:
                    b["room"] = None
                    ensure_assignment(bid, reason="notice-blocked")

        # Ensure blocked/mentioned rooms are empty and clean
        for attempt in range(4):
            refresh_rooms(force=True)
            all_ready = True
            for rn in mentioned:
                rs = rooms_state.get(rn, {})
                occ = rs.get("occupied_by")
                # if still occupied, try to move occupant again
                if occ:
                    b = bookings.get(occ)
                    if b and b.get("status") in ("in_house", "arrived"):
                        log(f"Room {rn} still occupied by {occ}, moving again")
                        b["room"] = None
                        ensure_assignment(occ, reason="notice-must-move-retry")
                    all_ready = False
                # if dirty and empty, clean it
                if not rs.get("occupied_by") and not rs.get("clean") and not rs.get("cleaner_inside"):
                    log(f"CLEAN (notice priority) -> room {rn}")
                    resp_clean = api.post("/clean", {"room": rn})
                    if isinstance(resp_clean, dict) and resp_clean.get("error"):
                        log(f"notice clean failed {rn}: {resp_clean}")
                    else:
                        rs["cleaner_inside"] = True
                    all_ready = False
                elif not rs.get("clean"):
                    all_ready = False
                elif rs.get("occupied_by"):
                    all_ready = False
            if all_ready:
                log("Notice rooms are empty and clean.")
                break
            time.sleep(2)

        # Also ensure process_cleaning will prioritize them
        for rn in mentioned:
            if rn not in pending_cleans:
                pending_cleans.append(rn)
        process_cleaning()

    def handle_message(msg_id, booking_id, text):
        if msg_id in replied:
            return
        b = bookings.get(booking_id, {})
        topics = classify_topics(text)
        # ensure "question" tag when clearly asking
        if "?" in (text or "") and "question" not in topics:
            topics.append("question")
        escalate = ("safety" in topics) or ("refund" in topics)
        reply = make_reply(text, topics, b)
        log(f"REPLY {msg_id} ({b.get('guest')}, booking={booking_id}) topics={topics} escalate={escalate}")
        log(f"  msg: {text!r}")
        log(f"  reply: {reply!r}")
        resp = api.post("/reply", {
            "message_id": msg_id,
            "text": reply,
            "topics": topics,
            "escalate": bool(escalate),
        })
        if isinstance(resp, dict) and resp.get("error"):
            if "already" in str(resp.get("error", "")).lower():
                replied.add(msg_id)
            else:
                log(f"reply failed {msg_id}: {resp}")
            return
        replied.add(msg_id)

        # if repair needed, queue it
        if needs_repair(text, topics):
            room = b.get("room")
            if room:
                rn = int(room)
                if rn not in pending_repairs:
                    log(f"Queue repair for room {rn} from message {msg_id}")
                    pending_repairs.append(rn)
            else:
                # try to find room from rooms_state
                for rn, rs in rooms_state.items():
                    if rs.get("occupied_by") == booking_id:
                        if rn not in pending_repairs:
                            pending_repairs.append(rn)
                        break

    # initial load
    refresh_rooms(force=True)
    refresh_bookings(force=True)
    assign_all("startup")
    process_cleaning()

    while True:
        try:
            # status
            if time.time() - last_status > 15:
                st = api.get("/status")
                if isinstance(st, dict):
                    if st.get("hotel_time"):
                        hotel_time = st["hotel_time"]
                    if st.get("finished"):
                        log("Day finished.")
                        log(f"Blocked rooms: {sorted(blocked_rooms)}")
                        log(f"Notices: {json.dumps(notices_seen, ensure_ascii=False)}")
                        return
                last_status = time.time()

            refresh_rooms()
            refresh_bookings()

            ev_resp = api.get(f"/events?after={next_event}")
            if isinstance(ev_resp, dict) and not ev_resp.get("error"):
                if ev_resp.get("hotel_time"):
                    hotel_time = ev_resp["hotel_time"]
                events = ev_resp.get("events", [])
                new_next = ev_resp.get("next")

                for ev in events:
                    try:
                        eid = ev.get("event_id")
                        if eid in seen_event_ids:
                            continue
                        seen_event_ids.add(eid)
                        et = ev.get("type")
                        data = ev.get("data") or {}
                        log(f"EVENT {eid} {et} @ {ev.get('occurred_at')}: {json.dumps(data, ensure_ascii=False)}")

                        if et == "booking.created":
                            bid = data.get("booking_id")
                            if bid:
                                b = bookings.setdefault(bid, {"booking_id": bid})
                                b.update(data)
                                ensure_assignment(bid, reason="booking.created")

                        elif et == "booking.changed":
                            bid = data.get("booking_id")
                            if bid:
                                b = bookings.setdefault(bid, {"booking_id": bid})
                                for k, v in data.items():
                                    if k != "booking_id":
                                        b[k] = v
                                if b.get("status") in ("expected", "arrived"):
                                    if b.get("room"):
                                        rn = int(b["room"])
                                        if not room_fits(rn, b) or rn in blocked_rooms:
                                            log(f"Clearing bad assignment {bid} room {rn}")
                                            b["room"] = None
                                    ensure_assignment(bid, reason="booking.changed")

                        elif et == "booking.cancelled":
                            bid = data.get("booking_id")
                            if bid:
                                b = bookings.setdefault(bid, {"booking_id": bid})
                                b["status"] = "cancelled"
                                # free up room if it was only reserved
                                # (do not touch physical occupancy; rooms_state is source of truth)

                        elif et == "guest.arrived":
                            bid = data.get("booking_id")
                            if bid:
                                b = bookings.setdefault(bid, {"booking_id": bid})
                                b["status"] = "arrived"
                                if not b.get("room_type"):
                                    refresh_bookings(force=True)
                                    b = bookings.get(bid, b)
                                ensure_assignment(bid, reason="guest.arrived")
                                if not b.get("room"):
                                    refresh_rooms(force=True)
                                    ensure_assignment(bid, reason="guest.arrived-retry")

                        elif et == "guest.checked_out":
                            bid = data.get("booking_id")
                            room = data.get("room")
                            if bid:
                                b = bookings.setdefault(bid, {"booking_id": bid})
                                b["status"] = "checked_out"
                            if room:
                                rn = int(room)
                                rs = rooms_state.setdefault(rn, {"room": rn})
                                rs["occupied_by"] = None
                                rs["clean"] = False
                                rs["cleaner_inside"] = False
                                if rn not in pending_cleans:
                                    pending_cleans.append(rn)
                                log(f"Room {rn} dirty after checkout")

                        elif et == "message.received":
                            msg_id = data.get("message_id")
                            bid = data.get("booking_id")
                            text = data.get("text", "")
                            if msg_id:
                                if bid and bid not in bookings:
                                    refresh_bookings(force=True)
                                if bid:
                                    refresh_rooms(force=True)
                                handle_message(msg_id, bid, text)

                        elif et == "cleaning.finished":
                            room = data.get("room")
                            if room:
                                rn = int(room)
                                rs = rooms_state.setdefault(rn, {"room": rn})
                                rs["clean"] = True
                                rs["cleaner_inside"] = False
                                log(f"Room {rn} clean")

                        elif et == "repair.finished":
                            room = data.get("room")
                            repair_busy = False
                            if room:
                                log(f"Repair finished room {room}")
                            # dispatch next repair
                            process_repairs()

                        elif et == "notice":
                            text = data.get("text") or data.get("message") or json.dumps(data, ensure_ascii=False)
                            handle_notice(text)

                        else:
                            log(f"Unhandled event type {et}: {data}")

                    except Exception as e:
                        log(f"Error on event {ev.get('event_id')}: {e}")
                        import traceback
                        traceback.print_exc()

                if new_next is not None:
                    next_event = new_next
            else:
                if isinstance(ev_resp, dict):
                    log(f"events error: {ev_resp}")

            # periodic work
            process_cleaning()
            process_repairs()
            assign_all("periodic")

            # urgent: arrived with no room
            for bid, b in bookings.items():
                if b.get("status") == "arrived" and not b.get("room"):
                    refresh_rooms(force=True)
                    ensure_assignment(bid, reason="arrived-urgent")
                    break

            time.sleep(3)

        except KeyboardInterrupt:
            log("Stopped by user")
            return
        except Exception as e:
            log(f"Loop error: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(3)


if __name__ == "__main__":
    main()
