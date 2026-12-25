"""Login accounts, browser sessions, personal access tokens and the login audit trail (schema core)."""
from datetime import datetime
from decimal import Decimal
from sqlalchemy import String,Boolean,DateTime,Integer,Numeric,Text,ForeignKey,Index,UniqueConstraint,text
from sqlalchemy.dialects.postgresql import ARRAY,JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ..db import Base,now
from ..models import uid

SCHEMA='core'
ROLES=('admin','member','viewer')


class User(Base):
    __tablename__='users'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    username:Mapped[str]=mapped_column(String(40),unique=True)
    display_name:Mapped[str]=mapped_column(String(80),default='')
    role:Mapped[str]=mapped_column(String(20),default='member')
    password_hash:Mapped[str]=mapped_column(String(200))
    active:Mapped[bool]=mapped_column(Boolean,default=True)
    must_change_password:Mapped[bool]=mapped_column(Boolean,default=True)
    # Scopes an administrator switched off for this person (core/policy.py).
    disabled_scopes:Mapped[list]=mapped_column(JSONB,default=list,server_default=text("'[]'::jsonb"))
    # Personal AI limits; NULL = the site default for members, no personal limit for admins (core/quota.py).
    ai_daily_calls:Mapped[int|None]=mapped_column(Integer,nullable=True)
    ai_monthly_usd:Mapped[Decimal|None]=mapped_column(Numeric(10,2),nullable=True)
    failed_attempts:Mapped[int]=mapped_column(Integer,default=0)
    locked_until:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    password_changed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    last_login_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class UserSession(Base):
    __tablename__='sessions'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(ForeignKey('core.users.id',ondelete='CASCADE'),index=True)
    token_hash:Mapped[str]=mapped_column(String(64),unique=True)
    remember:Mapped[bool]=mapped_column(Boolean,default=False)
    ip:Mapped[str]=mapped_column(String(64),default='')
    user_agent:Mapped[str]=mapped_column(String(300),default='')
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    last_seen_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class ApiToken(Base):
    """Personal access token for scripts and MCP clients; acts as its owner within `scopes`."""
    __tablename__='api_tokens'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(ForeignKey('core.users.id',ondelete='CASCADE'),index=True)
    name:Mapped[str]=mapped_column(String(100))
    token_hash:Mapped[str]=mapped_column(String(64),unique=True)
    prefix:Mapped[str]=mapped_column(String(16))
    scopes:Mapped[list]=mapped_column(JSONB,default=list,server_default=text("'[]'::jsonb"))
    space_ids:Mapped[list]=mapped_column(JSONB,default=list,server_default=text("'[]'::jsonb"))  # shared spaces it may use besides the personal one
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    last_used_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class UserIdentity(Base):
    """Another way to sign in as a user: somebody a provider vouches for (core/signup.py)."""
    __tablename__='user_identities'
    __table_args__=(UniqueConstraint('provider','subject'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(ForeignKey('core.users.id',ondelete='CASCADE'),index=True)
    provider:Mapped[str]=mapped_column(String(40))       # tailscale; free text, others may follow
    subject:Mapped[str]=mapped_column(String(200))       # who, in the provider's own terms
    email:Mapped[str]=mapped_column(String(200),default='')
    email_verified:Mapped[bool]=mapped_column(Boolean,default=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    last_used_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class SignupLink(Base):
    """Lets several people make their own account; only the hash of the link's secret is stored."""
    __tablename__='signup_links'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    token_hash:Mapped[str]=mapped_column(String(64),unique=True)
    note:Mapped[str]=mapped_column(String(80),default='')
    max_uses:Mapped[int]=mapped_column(Integer)
    uses:Mapped[int]=mapped_column(Integer,default=0)
    created_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class LoginEvent(Base):
    __tablename__='login_events'
    __table_args__=(Index('ix_core_login_events_ip_time','ip','created_at'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str|None]=mapped_column(String(36),nullable=True,index=True)
    username:Mapped[str]=mapped_column(String(40),default='')
    event:Mapped[str]=mapped_column(String(30))
    success:Mapped[bool]=mapped_column(Boolean,default=False)
    reason:Mapped[str]=mapped_column(Text,default='')
    ip:Mapped[str]=mapped_column(String(64),default='')
    user_agent:Mapped[str]=mapped_column(String(300),default='')
    detail:Mapped[dict]=mapped_column(JSONB,default=dict)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)


class Space(Base):
    """One ledger's border. A personal space has the id of its user (core/spaces.py)."""
    __tablename__='spaces'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    kind:Mapped[str]=mapped_column(String(20))  # personal | household
    name:Mapped[str]=mapped_column(String(80))
    created_by:Mapped[str|None]=mapped_column(String(36),nullable=True)
    version:Mapped[int]=mapped_column(Integer,default=1)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    archived_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class SpaceMember(Base):
    """Kept after someone leaves or their account is deleted, so what they recorded still has a name."""
    __tablename__='space_members'
    __table_args__={'schema':SCHEMA}
    space_id:Mapped[str]=mapped_column(ForeignKey('core.spaces.id',ondelete='CASCADE'),primary_key=True)
    user_id:Mapped[str]=mapped_column(String(36),primary_key=True,index=True)
    role:Mapped[str]=mapped_column(String(20))  # policy.SPACE_ROLES
    display_name:Mapped[str]=mapped_column(String(80),default='')
    joined_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    left_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class SpaceInvite(Base):
    """One use, 72 hours; only the hash of the link's secret is stored."""
    __tablename__='space_invites'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column(ForeignKey('core.spaces.id',ondelete='CASCADE'),index=True)
    role:Mapped[str]=mapped_column(String(20))
    token_hash:Mapped[str]=mapped_column(String(64),unique=True)
    invited_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    used_by:Mapped[str|None]=mapped_column(String(36),nullable=True)
    used_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class SpaceEvent(Base):
    """What happened in a household, for all its members except those who may not look into one of `account_ids`."""
    __tablename__='space_events'
    __table_args__=(Index('ix_core_space_events_space_time','space_id','at'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column(ForeignKey('core.spaces.id',ondelete='CASCADE'))
    actor_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    action:Mapped[str]=mapped_column(String(40))
    target:Mapped[str]=mapped_column(String(36),default='')
    account_ids:Mapped[list]=mapped_column(ARRAY(String(36)),default=list,server_default='{}')
    summary:Mapped[str]=mapped_column(Text,default='')
    at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class McpServer(Base):
    """An external MCP server this app connects to as a client. Only admins manage these (docs/mcp.md)."""
    __tablename__='mcp_servers'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    slug:Mapped[str]=mapped_column(String(24),unique=True)
    name:Mapped[str]=mapped_column(String(80))
    url:Mapped[str]=mapped_column(Text)
    auth_header:Mapped[str]=mapped_column(String(60),default='')
    encrypted_secret:Mapped[str]=mapped_column(Text,default='')
    enabled:Mapped[bool]=mapped_column(Boolean,default=False)
    members_allowed:Mapped[bool]=mapped_column(Boolean,default=False)
    daily_calls:Mapped[int]=mapped_column(Integer,default=100)
    # [{name,title,description,schema,read_only,hash,enabled,changed}]; nothing is callable until an admin enables it.
    tools:Mapped[list]=mapped_column(JSONB,default=list)
    server_info:Mapped[dict]=mapped_column(JSONB,default=dict)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_error:Mapped[str]=mapped_column(Text,default='')
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class McpCall(Base):
    """Who called which external tool and whether it worked. Arguments are deliberately not kept here."""
    __tablename__='mcp_calls'
    __table_args__=(Index('ix_core_mcp_calls_server_time','server_id','created_at'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    server_id:Mapped[str]=mapped_column(ForeignKey('core.mcp_servers.id',ondelete='CASCADE'))
    user_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    tool:Mapped[str]=mapped_column(String(128))
    ok:Mapped[bool]=mapped_column(Boolean,default=False)
    error:Mapped[str]=mapped_column(String(300),default='')
    duration_ms:Mapped[int]=mapped_column(Integer,default=0)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
