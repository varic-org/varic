"""How `box_rpc` reaches a box's agent. One module per `BOX_RPC_TRANSPORT` value, each with
`is_online(box_id)` and `call(box_id, op, args, timeout) -> reply`; `box_rpc` is the only caller.
"""
