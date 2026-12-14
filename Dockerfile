FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN useradd -m -u 1000 user
USER user
ENV PATH="/home/user/.local/bin:$PATH"
WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN pip install --user -r requirements.txt
COPY --chown=user app ./app
EXPOSE 7860
# Segredos (GEMINI_API_KEY) entram como variáveis de ambiente do serviço, nunca na imagem.
CMD ["sh", "-c", "uvicorn app.main:criar_app --factory --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips '*'"]
