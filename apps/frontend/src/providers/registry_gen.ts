// GENERATED — DO NOT EDIT. Source of truth: services/backend/devtools/providers.py.
// Regenerate: python3 infra/scripts/gen_providers.py (drift fails its --check).
import type { ProviderDef } from './types'

export type ProviderId = 'anthropic' | 'openai' | 'google' | 'openrouter' | 'endpoint'

export const REGISTRY: ProviderDef[] = [
  {
    "id": "anthropic",
    "label": "Claude",
    "vendor": "Anthropic",
    "long_label": "Claude",
    "harness": "claude",
    "dot": "type.fullstack.solid",
    "integration": "anthropic",
    "proxy": "anthropic",
    "proxied": true,
    "builtin": "claude",
    "hidden": false,
    "decides": null,
    "live_models": null,
    "models_page": null,
    "methods": [
      {
        "kind": "api_key",
        "personal": false,
        "label": "API key",
        "placeholder": "sk-ant-api03-…",
        "url": "https://console.anthropic.com/settings/keys",
        "pattern": "^sk-ant-(?!oat)[0-9A-Za-z_-]{10,}$",
        "blurb": "Billed per use to your Anthropic account."
      },
      {
        "kind": "subscription",
        "personal": true,
        "label": "Claude subscription",
        "action": "Sign in with Claude",
        "blurb": "Uses your Claude plan’s limits. Opens your browser to sign in."
      }
    ]
  },
  {
    "id": "openai",
    "label": "OpenAI",
    "vendor": "OpenAI",
    "long_label": "OpenAI",
    "harness": "codex",
    "dot": "type.backend.solid",
    "integration": "openai",
    "proxy": "openai/v1",
    "proxied": true,
    "builtin": "codex",
    "hidden": false,
    "decides": {
      "model": "gpt-6-luna",
      "name": "gpt-6-luna",
      "label": "OpenAI decisions",
      "rank": 1
    },
    "live_models": null,
    "models_page": null,
    "methods": [
      {
        "kind": "api_key",
        "personal": false,
        "label": "API key",
        "placeholder": "sk-proj-…",
        "url": "https://platform.openai.com/api-keys",
        "pattern": "^sk-(?!ant-)[0-9A-Za-z_-]{16,}$",
        "blurb": "Billed per use to your OpenAI account."
      },
      {
        "kind": "chatgpt",
        "personal": true,
        "label": "ChatGPT sign-in",
        "action": "Sign in with ChatGPT",
        "blurb": "Uses your ChatGPT plan’s limits. You sign in with a short code in your browser."
      }
    ]
  },
  {
    "id": "google",
    "label": "Gemini",
    "vendor": "Google",
    "long_label": "Google Gemini",
    "harness": "pi",
    "dot": "type.frontend.solid",
    "integration": "gemini",
    "proxy": "google/v1beta",
    "proxied": true,
    "builtin": "gemini",
    "hidden": false,
    "decides": null,
    "live_models": null,
    "models_page": null,
    "methods": [
      {
        "kind": "api_key",
        "personal": false,
        "label": "API key",
        "placeholder": "AIza…",
        "url": "https://aistudio.google.com/apikey",
        "pattern": "^[0-9A-Za-z_.-]{20,}$",
        "blurb": "Google AI Studio keys are free to create."
      }
    ]
  },
  {
    "id": "openrouter",
    "label": "OpenRouter",
    "vendor": "OpenRouter",
    "long_label": "OpenRouter",
    "harness": "pi",
    "dot": "type.gateway.solid",
    "integration": null,
    "proxy": "openrouter/v1",
    "proxied": true,
    "builtin": null,
    "hidden": false,
    "decides": {
      "model": "jev",
      "name": "Jev 1.13",
      "label": "OpenRouter decisions",
      "rank": 1000
    },
    "live_models": "https://openrouter.ai/api/v1/models",
    "models_page": "https://openrouter.ai/models",
    "methods": [
      {
        "kind": "api_key",
        "personal": false,
        "label": "API key",
        "placeholder": "sk-or-v1-…",
        "url": "https://openrouter.ai/settings/keys",
        "pattern": "^sk-or-[0-9A-Za-z_-]{8,}$",
        "blurb": "One key for models from many vendors, billed by OpenRouter."
      }
    ]
  },
  {
    "id": "endpoint",
    "label": "My model",
    "vendor": "My model",
    "long_label": "Your server",
    "harness": "pi",
    "dot": "type.server.solid",
    "integration": null,
    "proxy": "endpoint",
    "proxied": true,
    "builtin": null,
    "hidden": false,
    "decides": null,
    "live_models": null,
    "models_page": null,
    "methods": [
      {
        "kind": "server",
        "personal": false,
        "label": "Your server",
        "blurb": "A model server you run. Your code and prompts go to it and nowhere else."
      }
    ]
  }
]
