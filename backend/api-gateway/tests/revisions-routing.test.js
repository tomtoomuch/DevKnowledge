const http = require("node:http");
const request = require("supertest");
const { createApp } = require("../src/app");

test("revision routes require read access and never relay writes or arbitrary subpaths", async () => {
    const seen = [];
    const upstream = http.createServer((req, res) => {
        seen.push(req.url); res.writeHead(200, {"Content-Type":"application/json"}); res.end('{}');
    });
    await new Promise(resolve => upstream.listen(0, "127.0.0.1", resolve));
    try {
        let allowed = true;
        const app = createApp({kmsBaseUrl: `http://127.0.0.1:${upstream.address().port}`, sessionLookup: async cookie =>
            cookie ? {user_id:"reader", username:"reader", roles:["READER"], permissions: allowed ? ["knowledge.read"] : []} : null});
        const path = '/api/v1/knowledges/10000000-0000-0000-0000-000000000001/revisions';
        const cookie = 'dk_session=' + 'a'.repeat(64);
        await request(app).get(path).expect(401);
        await request(app).get(path).set('Cookie', cookie).expect(200);
        await request(app).get(path + '/0').set('Cookie', cookie).expect(200);
        await request(app).post(path).set('Cookie', cookie).send({}).expect(404);
        await request(app).get(path + '/other').set('Cookie', cookie).expect(404);
        allowed = false;
        await request(app).get(path).set('Cookie', cookie).expect(403);
        expect(seen).toEqual([path, path + '/0']);
    } finally { upstream.closeAllConnections(); await new Promise(resolve => upstream.close(resolve)); }
});
