"""Imports the trusted medicine documents into the assistant's knowledge base.

    python -m scripts.import_medicine_documents            # new and changed files
    python -m scripts.import_medicine_documents --prune    # also delete removed files

Reads knowledge_base/documents/*.md (see knowledge_base/README.md), splits
each document into chunks, embeds them and stores them in Postgres (pgvector).
Unchanged files are skipped, so it is cheap to run after every edit.
"""
import argparse
import asyncio
import sys
from pathlib import Path

from app.application.use_cases.assistant.import_medicine_documents import (
    ImportMedicineDocumentsUseCase,
)
from app.infrastructure.database.models.medicine_knowledge import (
    MedicineChunkModel, MedicineDocumentModel,
)
from app.infrastructure.database.pgvector import enable_pgvector
from app.infrastructure.database.repositories.medicine_knowledge_repository import (
    SQLAlchemyMedicineKnowledgeRepository,
)
from app.infrastructure.database.session import AsyncSessionLocal, Base, engine
from app.interfaces.api.deps import get_embedding_service

DEFAULT_FOLDER = Path(__file__).resolve().parent.parent / "knowledge_base" / "documents"


async def main(folder: Path, prune: bool) -> int:
    if not folder.is_dir():
        print(f"No folder {folder}")
        return 1
    if not await enable_pgvector(engine):
        print("This database has no pgvector extension. Install it (see knowledge_base/README.md).")
        return 1
    async with engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all,
            tables=[MedicineDocumentModel.__table__, MedicineChunkModel.__table__],
        )

    print("Loading the embedding model (downloaded on first use)...")
    async with AsyncSessionLocal() as session:
        report = await ImportMedicineDocumentsUseCase(
            SQLAlchemyMedicineKnowledgeRepository(session), get_embedding_service()
        ).execute(folder, prune=prune)
    await engine.dispose()

    for name in report.imported:
        print(f"  imported  {name}")
    for name in report.unchanged:
        print(f"  unchanged {name}")
    for line in report.rejected:
        print(f"  REJECTED  {line}")
    print(f"{len(report.imported)} imported ({report.chunks} chunks), "
          f"{len(report.unchanged)} unchanged, {len(report.rejected)} rejected, "
          f"{report.deleted} deleted.")
    return 1 if report.rejected else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--prune", action="store_true",
                        help="delete documents whose file is no longer in the folder")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.folder, args.prune)))
