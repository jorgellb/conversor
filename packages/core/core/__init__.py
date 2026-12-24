"""Núcleo compartido por la API, la API interna, beat y los workers."""
import os

# onnxruntime (quitar-fondo, la voz de pdf-a-audio) manda de fábrica avisos de uso a Microsoft, también en Linux. En las
# imágenes lo apaga el Dockerfile; aquí, en el resto (D-423).
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
