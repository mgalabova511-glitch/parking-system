import cv2
import easyocr
import requests
import time
from database import ParkingDB
import logging
import re
import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# ================= КОНФИГУРАЦИЯ =================
ESP_IP = "192.168.4.1"
CAPTURE_URL = f"http://{ESP_IP}/capture" //endpoints
OPEN_URL = f"http://{ESP_IP}/open"
CLOSE_URL = f"http://{ESP_IP}/close"
STATUS_URL = f"http://{ESP_IP}/status"

# РАЗШИРЕНА ROI – покрива по-голяма част от кадъра
ROI_CONFIG = {
    'x': 20,
    'y': 100,
    'width': 360,
    'height': 160
}

MIN_CONFIDENCE = 0.45 # колко е сигурен резултата на разпонаването 
COOLDOWN_SECONDS = 30
CAPTURE_INTERVAL = 1.0
CLOSE_DELAY = 5           # ⏱ секунди без засичане, след които бариерата се затваря

# ================= ИНИЦИАЛИЗАЦИЯ =================
db = ParkingDB()
reader = easyocr.Reader(['en'], gpu=False)
cooldown = {}
last_detection_time = 0   # време на последно засичане
barrier_open = False      # състояние на бариерата (локално)

logging.info("🚀 AI Engine Started")

# ================= HTTP RETRY =================
def get_with_retry(url, retries=3, timeout=5):
    for attempt in range(retries):
        try:
            response = requests.get(url, timeout=timeout)
            if response.status_code == 200:
                return response
        except Exception as e:
            logging.warning(f"⚠️ Request failed ({attempt+1}/{retries}): {e}")
        time.sleep(1)
    return None

# ================= НОРМАЛИЗАЦИЯ И ВАЛИДАЦИЯ =================
def normalize_plate(text):
    text = text.upper().replace(" ", "").replace("-", "")
    
    # Определи дължината на префикса (1 или 2 букви)
    if len(text) >= 2 and text[0].isalpha() and text[1].isalpha():
        prefix_len = 2
    elif len(text) >= 1 and text[0].isalpha():
        prefix_len = 1
    else:
        return text

    prefix = text[:prefix_len]
    digits = text[prefix_len:prefix_len + 4]
    suffix = text[prefix_len + 4:]

    digits = digits.replace('O', '0').replace('I', '1').replace('S', '5').replace('B', '8')
    prefix = prefix.replace('0', 'O').replace('1', 'I')
    suffix = suffix.replace('0', 'O').replace('1', 'I')
    
    return prefix + digits + suffix

def validate_plate(text):
    text = normalize_plate(text)
    # Поддържа 1 или 2 букви отпред, 4 цифри, 2 букви отзад
    pattern = r'^[A-Z]{1,2}[0-9]{4}[A-Z]{2}$'
    if re.match(pattern, text):
        return text
    return None

# ================= CAPTURE =================
def capture_image():
    response = get_with_retry(CAPTURE_URL, retries=3, timeout=8)
    if response is None:
        logging.error("❌ Capture failed after retries")
        return None

    img_array = np.frombuffer(response.content, dtype=np.uint8)
    img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

    if img is not None:
        img = cv2.flip(img, 1)  # огледално (по избор)

    return img

# ================= PROCESS =================
def process_frame(frame, roi_config):
    if frame is None:
        return None, []

    h, w, _ = frame.shape
    roi_x = roi_config['x']
    roi_y = roi_config['y']
    roi_w = roi_config['width']
    roi_h = roi_config['height']

    # Проверка дали ROI се побира
    if roi_y + roi_h > h or roi_x + roi_w > w:
        logging.warning(f"⚠️ ROI извън кадъра! Коригирайте настройките. Frame: {w}x{h}")
        return frame, []

    roi = frame[roi_y:roi_y + roi_h, roi_x:roi_x + roi_w]

    # Подобрено预处理 – по-силен контраст
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    blurred = cv2.GaussianBlur(enhanced, (5, 5), 0)

    results = reader.readtext(blurred)

    detected_plates = []
    for (bbox, text, prob) in results:
        if prob > MIN_CONFIDENCE:
            plate = validate_plate(text)
            if plate:
                detected_plates.append((plate, prob))
                # Показваме резултата върху ROI
                cv2.putText(roi, f"{plate} ({prob:.2f})", (10, 30),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

    # Рисуваме правоъгълник върху целия кадър
    cv2.rectangle(frame, (roi_x, roi_y), (roi_x + roi_w, roi_y + roi_h),
                  (0, 255, 0), 2)
    cv2.putText(frame, "Detection Zone", (roi_x, roi_y - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

    return frame, detected_plates

# ================= BARRIER =================
def open_barrier():
    global barrier_open
    response = get_with_retry(OPEN_URL, retries=2, timeout=3)
    if response:
        logging.info("🟢 Barrier OPENED")
        barrier_open = True
        return True
    logging.error("❌ Barrier open failed")
    return False

def close_barrier():
    global barrier_open
    response = get_with_retry(CLOSE_URL, retries=2, timeout=3)
    if response:
        logging.info("🔴 Barrier CLOSED")
        barrier_open = False
        return True
    logging.error("❌ Barrier close failed")
    return False

# ================= MAIN =================
def main():
    global last_detection_time, barrier_open

    logging.info(f"✅ Connecting to ESP32 at {ESP_IP}")

    response = get_with_retry(STATUS_URL, retries=5, timeout=5)
    if response is None:
        logging.error("❌ Не мога да се свържа с ESP32")
        return

    logging.info(f"✅ ESP32 connected: {response.text}")

    # Затваряме бариерата при старт (синхронизираме локалното състояние)
    close_barrier()
    last_detection_time = time.time()

    logging.info("✅ AI Engine running...")
    frame_count = 0

    while True:
        try:
            frame = capture_image()

            if frame is None:
                logging.warning("⚠️ No image received, retrying...")
                time.sleep(2)
                continue

            frame_count += 1
            processed_frame, detected_plates = process_frame(frame, ROI_CONFIG)

            # Ако има засичане, обновяваме last_detection_time
            if detected_plates:
                last_detection_time = time.time()

            for plate, confidence in detected_plates:
                current_time = time.time()

                if plate in cooldown:
                    elapsed = current_time - cooldown[plate]
                    if elapsed < COOLDOWN_SECONDS:
                        continue

                logging.info(f"🚗 Detected: {plate} ({confidence:.2%})")
                result = db.process_car(plate)

                if result['success']:
                    open_barrier()
                    cooldown[plate] = current_time

            # Автоматично затваряне след CLOSE_DELAY секунди без засичане
            if barrier_open and (time.time() - last_detection_time) > CLOSE_DELAY:
                close_barrier()

            if processed_frame is not None:
                # Показваме оставащото време до затваряне, ако бариерата е отворена
                if barrier_open:
                    time_left = max(0, CLOSE_DELAY - (time.time() - last_detection_time))
                    cv2.putText(processed_frame, f"Closing in: {time_left:.1f}s", 
                                (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
                
                cv2.putText(processed_frame, f"Frame: {frame_count}", (10, 30),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                cv2.imshow('Smart Parking - AI Vision', processed_frame)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

            time.sleep(CAPTURE_INTERVAL)

        except KeyboardInterrupt:
            break
        except Exception as e:
            logging.error(f"❌ Error: {e}")
            time.sleep(2)

    cv2.destroyAllWindows()
    logging.info("✅ System stopped")

if __name__ == "__main__":
    main()