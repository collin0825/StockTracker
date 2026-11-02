"""Read-only PostgreSQL storage measurements and explicit retention policy."""
from sqlalchemy import text,select,func
from .models import Bar


def storage_state(db):
    from .retention import policy
    retention=policy(db)
    database_bytes=db.scalar(text('SELECT pg_database_size(current_database())'))
    count=db.scalar(select(func.count()).select_from(Bar))
    bar_bytes=db.scalar(text("SELECT pg_total_relation_size('daily_bar_versions')"))
    tables=[dict(row) for row in db.execute(text('''SELECT relname AS name,n_live_tup AS estimated_rows,
        pg_total_relation_size(relid) AS total_bytes,
        pg_table_size(relid) AS table_bytes,
        pg_indexes_size(relid) AS index_bytes
        FROM pg_stat_user_tables WHERE schemaname='public'
        ORDER BY pg_total_relation_size(relid) DESC''')).mappings()]
    measured=bar_bytes/count if count else None
    return {'database_bytes':database_bytes,'bar_rows':count,'bar_total_bytes':bar_bytes,'measured_bytes_per_bar':measured,
        'planning_bytes_per_bar':max(1024,round((measured or 512)*1.5)),'tables':tables,
        'daily_sessions_per_year':250,'automatic_deletion_enabled':retention['enabled'],
        'policies':[
            {'type':'日線、財報、法人結構化數據','retention':'永久保存','detail':'不因新聞清理刪除；相同來源去重，修訂另存版本。'},
            {'type':'新聞與公告摘要','retention':str(retention['news_days'])+' 天','detail':'每日清理；採發布時間與首次收集時間較早者。'},
            {'type':'事件摘要與網站索引','retention':str(min(retention['digest_days'],retention['news_days']))+' 天','detail':'避免過期消息留在整理副本中。'},
            {'type':'報告與通知文字副本','retention':str(retention['report_days'])+' 天','detail':'到期清理內含新聞的報告快照；Telegram端與既有備份另計。'},
            {'type':'回測、帳務、工作與成本紀錄','retention':'永久保存','detail':'不受新聞期限影響；回測含資料快照。'},
            {'type':'週／月／年 K 與均線','retention':'查詢時計算','detail':'由日線彙整，不另外保存四份行情。'},
            {'type':'即時五檔','retention':'每檔最新一筆','detail':'目前只保存最新快照，不累積逐筆或每秒歷史；更新仍會產生 WAL 與待回收的舊列。'},
            {'type':'原始網站全文、圖表圖片與爬蟲頁面','retention':'未全面保存','detail':'新聞以標題／摘要／連結為主，圖表由前端繪製。'}],
        'notes':['此數值包含目前資料庫的資料表、索引與 TOAST，不包含 pg_wal、其他資料庫、容器映像或外部備份。',
                 '資料表列數為 PostgreSQL 統計估計值；日線總筆數另以 COUNT 實測。',
                 '圖表回傳的根數／補抓月數不是資料保存期限；關閉服務不會刪除 named volume。']}
