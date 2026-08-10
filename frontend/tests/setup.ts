// 测试环境配置
import '@testing-library/jest-dom';
import { vi } from 'vitest';

// Preserve native AbortController/AbortSignal before jsdom overwrites them
// Needed by react-router which uses Node.js native Request
const nativeAbortController = (globalThis as any).AbortController;
const nativeAbortSignal = (globalThis as any).AbortSignal;

// Mock window.matchMedia（Ant Design 依赖）
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});

// Mock localStorage for all tests
const localStorageMock = (() => {
  let store: Record<string, string> = {};
  return {
    getItem: vi.fn((key: string) => store[key] ?? null),
    setItem: vi.fn((key: string, value: string) => { store[key] = value; }),
    removeItem: vi.fn((key: string) => { delete store[key]; }),
    clear: vi.fn(() => { store = {}; }),
    get length() { return Object.keys(store).length; },
    key: vi.fn((index: number) => Object.keys(store)[index] ?? null),
  };
})();
Object.defineProperty(window, 'localStorage', { value: localStorageMock, writable: true });

// Mock scrollTo
window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;

// Mock Element.prototype.scrollIntoView (jsdom does not implement it)
Element.prototype.scrollIntoView = vi.fn();

// Restore native AbortController/AbortSignal for react-router compatibility
// jsdom's AbortSignal is not compatible with Node's native Request()
if (nativeAbortController) {
  (globalThis as any).AbortController = nativeAbortController;
}
if (nativeAbortSignal) {
  (globalThis as any).AbortSignal = nativeAbortSignal;
}
