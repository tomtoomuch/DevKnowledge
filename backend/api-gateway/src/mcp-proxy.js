const http = require("node:http");
const { sessionCookie } = require("./session-auth");

const REQUEST = ["accept", "content-type", "mcp-protocol-version", "mcp-session-id", "last-event-id"];
const RESPONSE = ["content-type", "allow", "mcp-protocol-version", "mcp-session-id", "retry-after"];

function createMcpProxy(baseUrl) {
    const origin = new URL(baseUrl);
    if (origin.protocol !== "http:" || origin.hostname !== "mcp" || origin.port !== "8001" ||
        origin.username || origin.password || origin.pathname !== "/" || origin.search || origin.hash) {
        throw new Error("MCP_BASE_URL must be the private http://mcp:8001 origin");
    }
    return function relay(req, res) {
        res.setHeader("Cache-Control", "no-store");
        if (req.originalUrl !== "/mcp") return res.status(404).json({ detail: "Route not found" });
        if (!["POST", "GET", "DELETE"].includes(req.method)) {
            return res.set("Allow", "POST, GET, DELETE").status(405).end();
        }
        const cookie = sessionCookie(req.headers.cookie);
        if (!cookie) return res.status(401).json({ detail: "Authentication required" });
        const headers = { cookie };
        const hop = new Set((req.headers.connection || "").toLowerCase().split(",").map(x => x.trim()));
        if (hop.has("cookie")) return res.status(401).json({ detail: "Authentication required" });
        for (const key of REQUEST) {
            if (req.headers[key] !== undefined && !hop.has(key)) headers[key] = req.headers[key];
        }
        const body = Buffer.isBuffer(req.body) ? req.body : Buffer.alloc(0);
        headers["content-length"] = body.length;
        let timer, incoming;
        const fail = (status) => {
            if (res.destroyed || res.writableEnded) return;
            if (res.headersSent) return res.destroy();
            for (const key of RESPONSE) res.removeHeader(key);
            res.status(status).json({ detail: status === 504 ? "MCP timed out" : "MCP service unavailable" });
        };
        const upstream = http.request(origin, { path: "/mcp", method: req.method, headers }, response => {
            incoming = response;
            if (response.statusCode >= 300 && response.statusCode < 400) {
                response.destroy();
                return fail(502);
            }
            const hop = new Set((response.headers.connection || "").toLowerCase().split(",").map(x => x.trim()));
            for (const key of RESPONSE) {
                if (response.headers[key] !== undefined && !hop.has(key)) res.setHeader(key, response.headers[key]);
            }
            res.status(response.statusCode);
            response.on("error", () => fail(502));
            response.pipe(res);
        });
        timer = setTimeout(() => { fail(504); upstream.destroy(); }, 60000);
        upstream.on("error", () => fail(502));
        res.on("close", () => { clearTimeout(timer); incoming?.destroy(); upstream.destroy(); });
        upstream.end(body);
    };
}
module.exports = { createMcpProxy };
