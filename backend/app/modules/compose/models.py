"""Roles that administrators made themselves, and the versions of a flow. Lives in public, next to the flows."""
from datetime import datetime
from sqlalchemy import Boolean,DateTime,ForeignKey,Index,Integer,String,Text,UniqueConstraint,text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid


class ResearchRole(Base):
    """An AI role somebody made. Its name, its switch and its limits are those of the row in `agents` with the same number,
    so that a call of it is counted and paid for like any other."""
    __tablename__='research_roles'
    id:Mapped[str]=mapped_column(ForeignKey('agents.id'),primary_key=True)
    kind:Mapped[str]=mapped_column(String(20),default='analysis')   # analysis, or objection: looks for what speaks against the others
    text:Mapped[str]=mapped_column(Text)                            # the prompt it was made with; newer ones are in prompt_versions
    data:Mapped[list]=mapped_column(JSONB,default=list)             # what it may read (data.py)
    fields:Mapped[list]=mapped_column(JSONB,default=list)           # up to three fields of its own: name, kind, options
    route:Mapped[dict]=mapped_column(JSONB,default=dict)            # which model, unless a flow says otherwise
    template:Mapped[str]=mapped_column(String(20),default='')
    archived:Mapped[bool]=mapped_column(Boolean,default=False)
    trial:Mapped[dict]=mapped_column(JSONB,default=dict)            # how the last trial went, without what the model wrote
    created_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class FlowVersion(Base):
    """`layout`: the steps of a flow in layers (layout.py). One that was in use is never changed again; a draft can be. A
    flow without a version in use has the steps of its `agent_ids`. `origin`: those steps, kept to go back to."""
    __tablename__='flow_versions'
    __table_args__=(UniqueConstraint('flow_id','version'),
        Index('ux_flow_versions_active','flow_id',unique=True,postgresql_where=text("status='active'")),
        Index('ux_flow_versions_draft','flow_id',unique=True,postgresql_where=text("status='draft'")))
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    flow_id:Mapped[str]=mapped_column(ForeignKey('workflow_events.id'))
    version:Mapped[int]=mapped_column(Integer)
    layout:Mapped[dict]=mapped_column(JSONB)
    origin:Mapped[bool]=mapped_column(Boolean,default=False)
    note:Mapped[str]=mapped_column(String(200),default='')
    status:Mapped[str]=mapped_column(String(10),default='draft')   # draft, active, old
    created_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    activated_by:Mapped[str|None]=mapped_column(String(36),nullable=True)
    activated_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    trial:Mapped[dict]=mapped_column(JSONB,default=dict)
