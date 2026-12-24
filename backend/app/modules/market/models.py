"""RAG chunks for announcements and news. Lives in public, alongside the market tables."""
from datetime import datetime
from pgvector.sqlalchemy import Vector
from sqlalchemy import String,Text,DateTime,Integer,Index
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid
from ...core.embeddings import VECTOR_DIM


class DocumentChunk(Base):
    __tablename__='document_chunks'
    __table_args__=(Index('ix_document_chunks_embedding','embedding',postgresql_using='hnsw',postgresql_with={'m':16,'ef_construction':64},postgresql_ops={'embedding':'vector_cosine_ops'}),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    source_kind:Mapped[str]=mapped_column(String(20),default='event')
    source_ref:Mapped[str]=mapped_column(String(36),index=True)
    source_name:Mapped[str]=mapped_column(String(60),default='')
    instrument_id:Mapped[str|None]=mapped_column(String(40),nullable=True,index=True)
    title:Mapped[str]=mapped_column(Text,default='')
    content:Mapped[str]=mapped_column(Text)
    url:Mapped[str]=mapped_column(Text,default='')
    published_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True,index=True)
    chunk_index:Mapped[int]=mapped_column(Integer,default=0)
    content_hash:Mapped[str]=mapped_column(String(64),unique=True)
    embedding=mapped_column(Vector(VECTOR_DIM),nullable=True)
    embedding_model:Mapped[str|None]=mapped_column(String(80),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
