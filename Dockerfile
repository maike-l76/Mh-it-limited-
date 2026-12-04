FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Long polling: the bot connects out to Telegram, no open port needed.
CMD ["python", "bot.py"]
