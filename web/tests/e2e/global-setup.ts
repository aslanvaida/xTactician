import { execSync } from "node:child_process";

// An isolated Redis for e2e: keys and pub/sub channels can't collide with a live demo.
export default function globalSetup(): void {
  const running = execSync("docker ps --filter name=xt-e2e-redis --format '{{.Names}}'", { encoding: "utf8" }).trim();
  if (!running) execSync("docker run -d --rm --name xt-e2e-redis -p 6380:6379 redis:8.8.4", { stdio: "inherit" });
  for (let i = 0; i < 50; i++) {
    try {
      if (execSync("docker exec xt-e2e-redis redis-cli ping", { encoding: "utf8" }).includes("PONG")) {
        execSync("docker exec xt-e2e-redis redis-cli flushall");
        return;
      }
    } catch {
      /* not ready yet */
    }
    execSync("sleep 0.2");
  }
  throw new Error("e2e redis did not start");
}
