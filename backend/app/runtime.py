from .config import settings


def llm_flags(db=None):
    from .models import AppSetting
    if db is None:
        from .db import Session
        with Session() as session:return llm_flags(session)
    row=db.get(AppSetting,'llm')
    value=row.value if row else {}
    return {'enabled':value.get('enabled',settings().llm_enabled),'allow_paid_llm':value.get('allow_paid_llm',settings().allow_paid_llm)}
