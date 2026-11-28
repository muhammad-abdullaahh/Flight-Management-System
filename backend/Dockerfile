# Use official lightweight Python image
FROM python:3.12-slim

# Set environment variables:
# - PYTHONDONTWRITEBYTECODE: Prevents Python from writing .pyc files to disk
# - PYTHONUNBUFFERED: Ensures log output is flushed immediately to console
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8081

# Set the working directory inside the container
WORKDIR /app

# Copy dependency definition first to leverage Docker layer caching
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the backend codebase
COPY . /app/

# Expose the application port
EXPOSE 8081

# Run the multithreaded server (initializes tables and starts WSGI server)
CMD ["python", "server.py"]
