"""boxlink: the ASGI service that holds each box's outbound channel (WebSocket, or long-poll
when a proxy strips Upgrade) and bridges `devtools.box_rpc` requests over Redis to it.

A separate process on purpose: gunicorn's three sync workers would be eaten by three boxes
holding sockets open. Same image as the backend; Django is set up for the ORM (token lookup)
only. Run: `uvicorn boxlink.app:app --workers 1 --ws-ping-interval 20`.
"""
