"use strict";

function createIngestProxy(origin, token) {
    if (origin !== "http://knowledge-ingest:8010" || !/^[A-Za-z0-9_-]{32,128}$/.test(token || "")) {
        throw new Error("Invalid ingestion service configuration");
    }
    return async (req, res) => {
        if (!req.principal) return res.status(401).json({ detail: "Authentication required" });
        const headers = {
            Authorization: "Bearer " + token,
            "X-Ingestion-Principal": req.principal.user_id,
            Accept: "application/json",
        };
        let body;
        if (req.method === "POST") {
            if (!req.is("application/json") || !Buffer.isBuffer(req.body)) {
                return res.status(415).json({ detail: "JSON required" });
            }
            headers["Content-Type"] = "application/json";
            body = req.body;
        }
        try {
            const response = await fetch(origin + req.path.slice("/api/v1".length), {
                method: req.method, headers, body, redirect: "error", signal: AbortSignal.timeout(4000),
            });
            if (response.status >= 500) throw new Error("Ingestion upstream unavailable");
            const payload = await response.json();
            res.status(response.status).json(payload);
        } catch {
            res.status(503).json({ detail: "Ingestion service unavailable" });
        }
    };
}

module.exports = { createIngestProxy };
