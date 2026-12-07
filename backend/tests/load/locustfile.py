"""Locust load mix: ~600 users — feed 60%, wardrobe 15%, stylist 10%, ingest 8%, tryon 5%, sizing 2%."""

from __future__ import annotations

import os
import random

from locust import HttpUser, between, task

TOKEN = os.getenv("LOCUST_ACCESS_TOKEN", "")
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}


class FiguraUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self) -> None:
        self.client.get("/health")

    @task(60)
    def feed(self) -> None:
        self.client.get("/v1/feed?limit=20", headers=HEADERS, name="/v1/feed")

    @task(15)
    def wardrobe(self) -> None:
        self.client.get("/v1/wardrobe/items?limit=20", headers=HEADERS, name="/v1/wardrobe/items")

    @task(10)
    def stylist_list(self) -> None:
        self.client.get(
            "/v1/stylist/conversations",
            headers=HEADERS,
            name="/v1/stylist/conversations",
        )

    @task(8)
    def ingest(self) -> None:
        url = random.choice(
            [
                "https://www.zalando.se/example-product.html",
                "https://www2.hm.com/sv_se/productpage.html",
            ]
        )
        self.client.post(
            "/v1/ingest/links",
            headers=HEADERS,
            json={"url": url},
            name="/v1/ingest/links",
        )

    @task(5)
    def tryon_history(self) -> None:
        self.client.get("/v1/tryon/history", headers=HEADERS, name="/v1/tryon/history")

    @task(2)
    def sizing(self) -> None:
        self.client.get(
            "/v1/sizing/measurements",
            headers=HEADERS,
            name="/v1/sizing/measurements",
        )
