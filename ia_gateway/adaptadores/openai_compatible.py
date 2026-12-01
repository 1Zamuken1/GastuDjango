"""Adaptador para proveedores con API compatible con OpenAI (Groq, OpenRouter, etc.)."""

import re

import requests

from .base import (
    CredencialInvalida,
    LimiteTemporal,
    ModeloRetirado,
    ProveedorCaido,
    RespuestaLLM,
    SolicitudInvalida,
)

ESPERA_POR_DEFECTO_S = 30.0


def limpiar_mensaje_asistente(mensaje: dict) -> dict:
    """Copia del mensaje del asistente sin campos que otro modelo no acepta (reasoning)."""
    return {k: v for k, v in mensaje.items() if k in ("role", "content", "tool_calls")}


def _detalle_error(response) -> str:
    try:
        return response.json().get("error", {}).get("message", "") or response.text
    except Exception:
        return response.text or ""


class AdaptadorOpenAICompatible:
    """Una llamada a /chat/completions. No reintenta: eso lo decide el router."""

    def completar(self, *, url_base, api_key, modelo, mensajes, tools, formato_json,
                  max_tokens, temperatura, opciones, timeout) -> RespuestaLLM:
        payload = {
            "model": modelo,
            "messages": mensajes,
            "temperature": temperatura,
            "max_tokens": max_tokens,
            "stream": False,
            **(opciones or {}),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if formato_json:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        try:
            response = requests.post(
                f"{url_base}/chat/completions", headers=headers, json=payload, timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise ProveedorCaido(f"timeout: {exc}")
        except requests.exceptions.RequestException as exc:
            raise ProveedorCaido(f"conexion: {exc}")

        if response.status_code != 200:
            self._lanzar_error(response)
        return self._parsear(response)

    @staticmethod
    def _lanzar_error(response):
        status = response.status_code
        detalle = _detalle_error(response)
        texto = f"HTTP {status}: {detalle[:300]}"
        minusculas = detalle.lower()

        if status == 429:
            match = re.search(r"try again in ([\d\.]+)s", detalle)
            espera = float(match.group(1)) if match else ESPERA_POR_DEFECTO_S
            raise LimiteTemporal(espera_s=espera, detalle=texto)
        if status in (401, 403):
            raise CredencialInvalida(texto)
        if status == 413:
            raise LimiteTemporal(espera_s=60, detalle=texto)
        if status == 422:
            raise SolicitudInvalida(texto)
        if status == 410:
            raise ModeloRetirado(texto)
        if status == 404:
            if "model" in minusculas and (
                "decommission" in minusculas or "not found" in minusculas or "does not exist" in minusculas
            ):
                raise ModeloRetirado(texto)
            raise SolicitudInvalida(texto)
        if status == 400:
            if "model" in minusculas and ("decommission" in minusculas or "not found" in minusculas):
                raise ModeloRetirado(texto)
            raise SolicitudInvalida(texto)
        raise ProveedorCaido(texto)

    @staticmethod
    def _parsear(response) -> RespuestaLLM:
        try:
            data = response.json()
            choice = data["choices"][0]
            mensaje = choice["message"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProveedorCaido(f"respuesta sin choices: {str(response.text)[:300]}")
        usage = data.get("usage") or {}
        return RespuestaLLM(
            texto=(mensaje.get("content") or "").strip(),
            tool_calls=mensaje.get("tool_calls") or [],
            corte_por_longitud=choice.get("finish_reason") == "length",
            tokens_entrada=usage.get("prompt_tokens") or 0,
            tokens_salida=usage.get("completion_tokens") or 0,
            mensaje_crudo=mensaje,
        )
