from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from database import ParkingDB
import requests
import logging

# Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# FastAPI App
app = FastAPI(title="Smart Parking Admin", version="1.0")

# Database
db = ParkingDB()

# Static files & Templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

ESP_IP = "192.168.4.1"

# ============ ROUTES ============

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Главна страница с таблица"""
    try:
        logs = db.get_all_logs()
        return templates.TemplateResponse("index.html", {
            "request": request,
            "logs": logs
        })
    except Exception as e:
        logger.error(f"Error loading dashboard: {e}")
        return HTMLResponse(content=f"<h1>Error: {e}</h1>", status_code=500)

@app.get("/api/logs")
async def get_logs_api():
    """API endpoint за логовете"""
    try:
        logs = db.get_all_logs()
        return JSONResponse(content=[list(log) for log in logs])
    except Exception as e:
        logger.error(f"Error fetching logs: {e}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/api/parked")
async def get_parked_cars():
    """Връща само паркираните коли"""
    try:
        parked = db.get_parked_cars()
        return JSONResponse(content=[list(car) for car in parked])
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)
    
@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    try:
        rate = db.get_rate()  # Ensure this method works correctly
        return templates.TemplateResponse("settings.html", {"request": request, "rate": rate})
    except Exception as e:
        logger.error(f"Error loading settings page: {e}")
        return HTMLResponse(content=f"<h1>Error: {e}</h1>", status_code=500)

@app.post("/update-rate")
async def update_rate(request: Request):

    data = await request.form()
    rate = float(data["rate"])

    db.update_rate(rate)

    return {"status":"success"}


@app.get("/search")
async def search_logs(plate:str="", filter:str=""):

    logs = db.search_logs(plate,filter)

    return JSONResponse(content=[list(log) for log in logs])


@app.delete("/delete/{log_id}")
async def delete_log(log_id:int):

    db.delete_log(log_id)

    return {"status":"deleted"}


@app.post("/add-car")
async def add_car(request: Request):

    data = await request.form()

    plate = data["plate"]

    db.add_manual_car(plate)

    return {"status":"added"}

@app.get("/open-manual")
async def open_barrier_manual():
    """Ръчно отваряне на бариерата"""
    try:
        response = requests.get(f"http://{ESP_IP}/open", timeout=3)
        if response.status_code == 200:
            logger.info("✅ Manual barrier open successful")
            return {"status": "success", "message": "Бариерата е отворена"}
        else:
            return {"status": "error", "message": f"ESP32 код: {response.status_code}"}
    except requests.exceptions.Timeout:
        logger.error("❌ ESP32 timeout")
        return {"status": "error", "message": "Timeout - ESP32 не отговаря"}
    except Exception as e:
        logger.error(f"❌ Error: {e}")
        return {"status": "error", "message": str(e)}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "ok", "service": "Smart Parking API"}

# За стартиране: uvicorn main_web:app --reload --host 0.0.0.0 --port 8000
