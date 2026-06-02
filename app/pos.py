"""
Purplle Store Intelligence — POS Data Loader
Load POS transactions from CSV into the database.
"""

import csv
import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.database import async_session_factory
from app.models import PosTransaction

logger = logging.getLogger(__name__)


async def load_pos_data(csv_path: str = "data/pos_transactions.csv"):
    """
    Load POS transactions from CSV into the database on startup.
    Ignores duplicates (based on transaction_id).
    """
    path = Path(csv_path)
    if not path.exists():
        logger.warning(f"POS data file not found at {csv_path}. Skipping POS load.")
        return

    logger.info(f"Loading POS data from {csv_path}...")
    
    loaded_count = 0
    try:
        async with async_session_factory() as db:
            with open(path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                
                for row in reader:
                    # Basic validation
                    if not all(k in row for k in ['transaction_id', 'store_id', 'timestamp']):
                        continue
                        
                    # Insert ignoring duplicates
                    await db.execute(
                        text("""
                            INSERT OR IGNORE INTO pos_transactions 
                            (transaction_id, store_id, timestamp, amount, items, payment_method)
                            VALUES 
                            (:tx_id, :store_id, :timestamp, :amount, :items, :payment)
                        """),
                        {
                            "tx_id": row['transaction_id'],
                            "store_id": row['store_id'],
                            "timestamp": row['timestamp'],
                            "amount": float(row.get('amount', 0)),
                            "items": int(row.get('items', 0)),
                            "payment": row.get('payment_method'),
                        }
                    )
                    loaded_count += 1
            
            await db.commit()
            
        logger.info(f"Successfully loaded {loaded_count} POS transactions.")
        
    except Exception as e:
        logger.error(f"Failed to load POS data: {e}")
