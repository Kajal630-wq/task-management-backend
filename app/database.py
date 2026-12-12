from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./tasks.db")

# Database type detect karein aur uske hisaab se engine banayein
connect_args = {}
engine_kwargs = {"pool_pre_ping": True}  # dead connections auto-detect

if DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
elif DATABASE_URL.startswith("mysql"):
    # MySQL specific
    connect_args = {"charset": "utf8mb4"}
    engine_kwargs.update({
        "pool_recycle": 280,   # 5 min se pehle recycle
        "pool_size": 5,
        "max_overflow": 10,
    })
elif DATABASE_URL.startswith("postgresql"):
    # PostgreSQL (Neon) specific
    engine_kwargs.update({
        "pool_size": 5,
        "max_overflow": 10,
    })

engine = create_engine(DATABASE_URL, connect_args=connect_args, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()