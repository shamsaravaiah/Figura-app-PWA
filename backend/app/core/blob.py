from datetime import datetime, timedelta, timezone
from typing import BinaryIO
from uuid import UUID

from azure.storage.blob import BlobSasPermissions, ContentSettings, generate_blob_sas
from azure.storage.blob.aio import BlobServiceClient

from app.core.config import get_settings
from app.core.types import BLOB_CONTAINERS

_client: BlobServiceClient | None = None


def _parse_account(conn: str) -> tuple[str, str]:
    parts = dict(
        p.split("=", 1) for p in conn.split(";") if p and "=" in p
    )
    return parts.get("AccountName", "devstoreaccount1"), parts.get("AccountKey", "")


async def get_blob_client() -> BlobServiceClient:
    global _client
    if _client is None:
        settings = get_settings()
        _client = BlobServiceClient.from_connection_string(
            settings.azure_storage_connection_string
        )
    return _client


async def ensure_containers() -> None:
    client = await get_blob_client()
    for name in BLOB_CONTAINERS:
        try:
            container = client.get_container_client(name)
            await container.create_container()
        except Exception:
            pass


async def close_blob() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None


def blob_path(owner_id: UUID | None, asset_id: UUID, filename: str) -> str:
    prefix = str(owner_id) if owner_id else "system"
    return f"{prefix}/{asset_id}/{filename}"


async def upload_bytes(
    container: str,
    path: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> str:
    client = await get_blob_client()
    blob = client.get_blob_client(container, path)
    await blob.upload_blob(
        data,
        overwrite=True,
        content_settings=ContentSettings(content_type=content_type),
    )
    return path


async def upload_stream(
    container: str,
    path: str,
    stream: BinaryIO,
    content_type: str = "application/octet-stream",
) -> str:
    client = await get_blob_client()
    blob = client.get_blob_client(container, path)
    await blob.upload_blob(
        stream,
        overwrite=True,
        content_settings=ContentSettings(content_type=content_type),
    )
    return path


async def download_bytes(container: str, path: str) -> bytes:
    client = await get_blob_client()
    blob = client.get_blob_client(container, path)
    downloader = await blob.download_blob()
    return await downloader.readall()


async def delete_blob(container: str, path: str) -> None:
    client = await get_blob_client()
    blob = client.get_blob_client(container, path)
    try:
        await blob.delete_blob()
    except Exception:
        pass


def signed_upload_url(container: str, path: str) -> str:
    settings = get_settings()
    account_name, account_key = _parse_account(settings.azure_storage_connection_string)
    expiry = datetime.now(timezone.utc) + timedelta(minutes=settings.blob_sas_ttl_minutes)
    sas = generate_blob_sas(
        account_name=account_name,
        container_name=container,
        blob_name=path,
        account_key=account_key,
        permission=BlobSasPermissions(create=True, write=True),
        expiry=expiry,
    )
    base = _blob_base_url(settings.azure_storage_connection_string, account_name)
    return f"{base}/{container}/{path}?{sas}"


def signed_read_url(container: str, path: str) -> str:
    settings = get_settings()
    account_name, account_key = _parse_account(settings.azure_storage_connection_string)
    expiry = datetime.now(timezone.utc) + timedelta(minutes=settings.blob_sas_ttl_minutes)
    sas = generate_blob_sas(
        account_name=account_name,
        container_name=container,
        blob_name=path,
        account_key=account_key,
        permission=BlobSasPermissions(read=True),
        expiry=expiry,
    )
    base = _blob_base_url(settings.azure_storage_connection_string, account_name)
    return f"{base}/{container}/{path}?{sas}"


def _blob_base_url(conn: str, account_name: str) -> str:
    parts = dict(p.split("=", 1) for p in conn.split(";") if p and "=" in p)
    if "BlobEndpoint" in parts:
        return parts["BlobEndpoint"].rstrip("/")
    return f"https://{account_name}.blob.core.windows.net"
