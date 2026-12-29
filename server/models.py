from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

try:
    from server.db import Base
except ImportError:
    from db import Base

class RuleConfig(Base):
    __tablename__ = "rule_configs"
    id = Column(Integer, primary_key=True, index=True)
    max_daily_loss = Column(Float, default=100.0)
    max_daily_profit = Column(Float, default=300.0)
    cooldown_minutes = Column(Integer, default=30)
    trading_window_start = Column(String, default="00:00")
    trading_window_end = Column(String, default="23:59")
    updated_at = Column(DateTime, default=datetime.utcnow)

class DailyState(Base):
    __tablename__ = "daily_states"
    id = Column(Integer, primary_key=True, index=True)
    date_str = Column(String, unique=True, index=True)
    pnl = Column(Float, default=0.0)
    trades_count = Column(Integer, default=0)
    is_locked = Column(Boolean, default=False)
    lock_reason = Column(String, nullable=True)
    cooldown_until = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow)

class CalendarEntry(Base):
    __tablename__ = "calendar_entries"
    id = Column(Integer, primary_key=True, index=True)
    date_str = Column(String, index=True)
    symbol = Column(String, nullable=True)
    pnl = Column(Float, default=0.0)
    rule_broken = Column(Boolean, default=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class UnlockLog(Base):
    __tablename__ = "unlock_logs"
    id = Column(Integer, primary_key=True, index=True)
    date_str = Column(String, index=True)
    reason = Column(Text, nullable=False)
    previous_lock_reason = Column(String, nullable=True)
    unlocked_at = Column(DateTime, default=datetime.utcnow)
