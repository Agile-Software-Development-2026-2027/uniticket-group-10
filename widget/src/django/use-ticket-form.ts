import { createContext, useContext, useEffect, useState } from "react";
import { useI18n } from "../i18n";
import { registerTicketSwap } from "./htmx";

export const FIELD_UPDATE_EVENT = "FIELD_UPDATE_EVENT";

export type FieldUpdateDetail = {
  category_id: number | null;
  field_id: string | null;
  value: unknown;
  reset?: boolean;
};

type Detail = {
  target?: HTMLElement;
  elt?: HTMLElement;
  xhr?: XMLHttpRequest;
  failed?: boolean;
  error?: unknown;
};

type FieldElement = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

export function readFieldValue(el: FieldElement, root: ParentNode): unknown {
  if (el instanceof HTMLInputElement && el.type === "checkbox") {
    const group = el.name
      ? Array.from(root.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')).filter(
          (item) => item.name === el.name,
        )
      : [];
    return group.length > 1
      ? group.filter((item) => item.checked).map((item) => item.value)
      : el.checked;
  }
  if (el instanceof HTMLSelectElement && el.multiple) {
    return Array.from(el.selectedOptions, (opt) => opt.value);
  }
  return el.value;
}

export function useTicketForm() {
  const [selectedCategory, select] = useState("");
  const [formFields, setFormFields] = useState<Record<string, unknown>>({});
  const [loadingCategory, loading] = useState("");
  const [error, setError] = useState("");
  const t = useI18n();

  useEffect(() => {
    registerTicketSwap();
    let request: XMLHttpRequest | undefined;
    let disposed = false;
    let currentCategory: number | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const emit = (detail: FieldUpdateDetail) =>
      document.dispatchEvent(new CustomEvent<FieldUpdateDetail>(FIELD_UPDATE_EVENT, { detail }));

    const loaded = (event?: Event) => {
      const page = document.getElementById("assistant-page-content");
      if (
        event?.type === "htmx:afterSwap" &&
        (event as CustomEvent<Detail>).detail?.target !== page
      )
        return;
      const marker = page?.querySelector<HTMLElement>("[data-assistant-module]");
      const form = page?.querySelector<HTMLFormElement>(
        'form[method="post"][enctype="multipart/form-data"]',
      );
      if (form && marker?.dataset.url) {
        const url = new URL(marker.dataset.url, window.location.href);
        if (url.origin === window.location.origin) form.action = url.href;
      }

      const rawCategory = marker?.dataset.categoryId || "";
      const nextCategory =
        rawCategory && Number.isFinite(Number(rawCategory)) && Number(rawCategory) > 0
          ? Number(rawCategory)
          : null;
      select(rawCategory);

      if (nextCategory !== currentCategory) {
        clearTimeout(timer);
        currentCategory = nextCategory;
        setFormFields({});
        emit({ category_id: nextCategory, field_id: null, value: null, reset: true });
      }
    };

    const onFieldChange = (event: Event) => {
      const page = document.getElementById("assistant-page-content");
      const target = event.target;
      if (
        !page ||
        !(
          target instanceof HTMLInputElement ||
          target instanceof HTMLTextAreaElement ||
          target instanceof HTMLSelectElement
        ) ||
        !page.contains(target) ||
        (target instanceof HTMLInputElement && target.type === "file")
      ) {
        return;
      }

      const fieldId = (target.name || target.id || "").trim();
      if (!fieldId || fieldId === "csrfmiddlewaretoken") return;

      const value = readFieldValue(target, page);
      setFormFields((prev) => ({ ...prev, [fieldId]: value }));

      clearTimeout(timer);
      const detail: FieldUpdateDetail = {
        category_id: currentCategory,
        field_id: fieldId,
        value,
      };
      if (event.type === "input") {
        timer = setTimeout(() => emit(detail), 250);
      } else {
        emit(detail);
      }
    };

    const finished = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail ?? {};
      if (disposed || !request || detail.xhr !== request) return;
      if (detail.failed || detail.error || request.status === 0 || request.status >= 400)
        setError(t("Il caricamento del modulo non è riuscito. Riprova."));
      request = undefined;
      loading("");
    };

    const start = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail ?? {};
      if (detail.target?.id !== "assistant-page-content") return;
      setError("");
      request = detail.xhr;
      loading(detail.elt?.closest<HTMLElement>("a[data-ticket-id]")?.dataset.ticketId || "");
      request?.addEventListener("loadend", () => finished(event), { once: true });
    };

    const events: Record<string, EventListener> = {
      "htmx:afterSwap": loaded,
      "htmx:historyRestore": loaded,
      "htmx:beforeSend": start,
      "htmx:afterRequest": finished,
      "htmx:onLoadError": finished,
      input: onFieldChange,
      change: onFieldChange,
    };

    Object.entries(events).forEach(([name, handler]) => document.addEventListener(name, handler));
    loaded();

    return () => {
      disposed = true;
      clearTimeout(timer);
      Object.entries(events).forEach(([name, handler]) =>
        document.removeEventListener(name, handler),
      );
    };
  }, [t]);

  return { selectedCategory, formFields, loadingCategory, error };
}

export const TicketFormContext = createContext<{
  selectedCategory: string;
  formFields: Record<string, unknown>;
  loadingCategory: string;
  error: string;
}>({
  selectedCategory: "",
  formFields: {},
  loadingCategory: "",
  error: "",
});

export const useTicketFormContext = () => useContext(TicketFormContext);