"""What a chat turn on an Anthropic API key spent: every round of it, cached tokens too.

A turn that calls a tool is several requests, and with the system prompt cached the vendor
reports most of each prompt as cache reads and writes rather than `input_tokens`. Reading
the final response's two plain counts recorded a turn that sent ~8k tokens as "in 430".
"""

from agentbuilder import metrics


class TurnUsage(metrics.Usage):
    def totals(self, model):
        """`(tokens_input, tokens_output, cost_usd)` for the row. Input is everything sent:
        plain, read from the cache and written to it. Cost is the price seam's, which bills
        a read and a write at their own rates. All None when a round reported no usage."""
        got = self.tokens
        if not got or got['input_tokens'] is None or got['output_tokens'] is None:
            return None, None, None
        sent = got['input_tokens'] + (got['cache_read'] or 0) + (got['cache_write'] or 0)
        return sent, got['output_tokens'], metrics.cost_usd(model, got)
