import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import Base, engine
from .routers import admin, attendance, auth_router, chat, leaves, meetings, tasks, users

load_dotenv()

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Employee Task Management API")

# CORS — .env se read karega, warna default localhost
origins = [
    o.strip()
    for o in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # Vercel preview + local network IPs allow
    allow_origin_regex=r"https://.*\.vercel\.app|http://192\.168\.\d{1,3}\.\d{1,3}:\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(auth_router.router)
app.include_router(tasks.router)
app.include_router(users.router)
app.include_router(attendance.router)
app.include_router(leaves.router)
app.include_router(admin.router)
app.include_router(chat.router)
app.include_router(meetings.router)


@app.get("/")
def root():
    return {"message": "Task Management API is running 🚀"}


@app.post("/test")
def test(email: str, password: str):
    return {"email": email, "message": "user login successfully"}