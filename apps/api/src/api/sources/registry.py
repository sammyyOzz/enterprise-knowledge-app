from api.sources.base import Connector, SourceError

CONNECTOR_KINDS = ("web", "google_drive", "notion", "confluence")


def get_connector(kind: str) -> Connector:
    """A fresh connector (each holds its own HTTP client, so close it when done)."""
    if kind == "web":
        from api.sources.web import WebConnector

        return WebConnector()
    if kind == "google_drive":
        from api.sources.google_drive import GoogleDriveConnector

        return GoogleDriveConnector()
    if kind == "notion":
        from api.sources.notion import NotionConnector

        return NotionConnector()
    if kind == "confluence":
        from api.sources.confluence import ConfluenceConnector

        return ConfluenceConnector()
    raise SourceError(f"Unknown source type '{kind}'")
