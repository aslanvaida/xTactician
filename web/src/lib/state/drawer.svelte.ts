// The evidence drawer: one per match view, opened from any citation or source-row chip.
export interface DrawerRequest {
  citationId: string;
  verifier?: string; // outcome of the answer that cited it (verified / repaired / fallback / insufficient)
  context?: string; // e.g. "alert 15′ left" or "summary 40-45′"
}

class Drawer {
  current = $state<DrawerRequest | null>(null);
  opener: HTMLElement | null = null;
  open(req: DrawerRequest, opener?: EventTarget | null) {
    this.opener = opener instanceof HTMLElement ? opener : null;
    this.current = req;
  }
  close() {
    this.current = null;
    this.opener?.focus();
  }
}

export const drawer = new Drawer();
