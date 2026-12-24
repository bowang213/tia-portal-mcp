"""tia-portal-mcp: token-efficient MCP server for Siemens TIA Portal.

Core logic (service, mock backend, delta snapshots, compact responses) is
importable without the MCP SDK, pythonnet, or Windows. Windows-only pieces
are imported lazily and guarded.
"""

from .service import TiaService

__version__ = "0.1.0"
__all__ = ["TiaService", "__version__"]
