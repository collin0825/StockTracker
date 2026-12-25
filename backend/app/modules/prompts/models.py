"""What administrators wrote in place of a default prompt, every version of it. Lives in public, next to the flows."""
from datetime import datetime
from sqlalchemy import DateTime,Index,Integer,String,Text,UniqueConstraint,text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid


class PromptVersion(Base):
    """`scope`: '' for every flow, or the id of the one flow it is for. A text that was in use is never changed again;
    a draft can be. No row in use means the default of catalogue.py."""
    __tablename__='prompt_versions'
    __table_args__=(UniqueConstraint('prompt','scope','version'),
        Index('ux_prompt_versions_active','prompt','scope',unique=True,postgresql_where=text("status='active'")),
        Index('ux_prompt_versions_draft','prompt','scope',unique=True,postgresql_where=text("status='draft'")))
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    prompt:Mapped[str]=mapped_column(String(80))   # any code: catalogue.py has those of today
    scope:Mapped[str]=mapped_column(String(36),default='')
    version:Mapped[int]=mapped_column(Integer)
    text:Mapped[str]=mapped_column(Text)
    note:Mapped[str]=mapped_column(String(200),default='')
    status:Mapped[str]=mapped_column(String(10),default='draft')   # draft, active, old
    created_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    activated_by:Mapped[str|None]=mapped_column(String(36),nullable=True)
    activated_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    trial:Mapped[dict]=mapped_column(JSONB,default=dict)   # how the last trial went, without what the model wrote
