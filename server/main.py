from fastapi import FastAPI
from contextlib import asynccontextmanager

from server.api.routes import log, session
from server.api.dependencies import database

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    database.close()

app = FastAPI(title="Research Logger", lifespan=lifespan)

app.include_router(session.router)
app.include_router(log.router)

@app.get("/")
def root():
    return {"status": "running"}