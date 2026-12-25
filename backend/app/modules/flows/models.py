"""What the exchanges published about institutional trading. Shared market data: nothing here belongs to a person."""
from datetime import date,datetime
from sqlalchemy import String,DateTime,Date,BigInteger,Index
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now


class InstitutionalTrade(Base):
    """Net shares of one stock on one day. A stock that is missing on a published day was not traded by any of them.
    Small rows of their own instead of `fact_versions`: sixty days are 140,000 of them."""
    __tablename__='institutional_trades'
    __table_args__=(Index('ix_institutional_trades_date','date'),)
    instrument_id:Mapped[str]=mapped_column(String(40),primary_key=True)
    date:Mapped[date]=mapped_column(Date,primary_key=True)
    foreign_net:Mapped[int]=mapped_column(BigInteger)     # with the dealers of foreign brokers, as the exchanges add it up
    trust_net:Mapped[int]=mapped_column(BigInteger)
    dealer_net:Mapped[int]=mapped_column(BigInteger)
    total_net:Mapped[int]=mapped_column(BigInteger)
    source:Mapped[str]=mapped_column(String(60))
    ingested_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
