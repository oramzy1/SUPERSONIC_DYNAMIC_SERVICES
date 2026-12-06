// Keeps the Render free-tier API awake by requesting /health on a cron schedule.
// /health also runs a database query, which keeps the Supabase project active.

async function ping(env) {
  const started = Date.now();
  try {
    const res = await fetch(env.TARGET_URL, {
      headers: { "User-Agent": "sds-keepalive/1.0" },
      // A cold start on Render can take ~60 s; give it time to wake up.
      signal: AbortSignal.timeout(90_000),
    });
    const ms = Date.now() - started;
    console.log(JSON.stringify({ target: env.TARGET_URL, status: res.status, ms }));
    return { ok: res.ok, status: res.status, ms };
  } catch (err) {
    console.error(JSON.stringify({ target: env.TARGET_URL, error: String(err), ms: Date.now() - started }));
    return { ok: false, error: String(err) };
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(ping(env));
  },
};
