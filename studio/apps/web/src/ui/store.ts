// A very small store: one object, replaced on every change, read by React through a selector.

import { useRef, useSyncExternalStore } from "react";

export class Store<T extends object> {
  private listeners = new Set<() => void>();
  constructor(public state: T) {}
  get = () => this.state;
  set = (patch: Partial<T>) => {
    if (Object.entries(patch).every(([key, value]) => Object.is(this.state[key as keyof T], value))) return;
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  };
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
}

export function useStore<T extends object, R>(store: Store<T>, select: (state: T) => R): R {
  const last = useRef<{ state: T; select: (state: T) => R; value: R } | null>(null);
  const read = () => {
    const state = store.get();
    if (last.current?.state === state && last.current.select === select) return last.current.value;
    const value = select(state);
    // Equal arrays count as unchanged, so a selector may build one.
    const old = last.current?.value;
    const same = Array.isArray(old) && Array.isArray(value) && old.length === value.length && old.every((item, i) => Object.is(item, value[i]));
    last.current = { state, select, value: same ? (old as R) : value };
    return last.current.value;
  };
  return useSyncExternalStore(store.subscribe, read, read);
}
