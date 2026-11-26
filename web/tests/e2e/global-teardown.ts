import { execSync } from "node:child_process";

export default function globalTeardown(): void {
  try {
    execSync("docker stop xt-e2e-redis", { stdio: "ignore" });
  } catch {
    /* already gone */
  }
}
