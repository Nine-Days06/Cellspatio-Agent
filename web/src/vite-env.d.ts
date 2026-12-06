/// <reference types="vite/client" />

// plotly.js-dist-min 不带类型：给最小声明，避免 any 泄漏进业务代码
declare module 'plotly.js-dist-min' {
  interface PlotlyElement extends HTMLElement {
    on(
      event: string,
      handler: (event: { points?: { customdata?: unknown }[] }) => void,
    ): void
    purge(): void
  }
  interface PlotlyModule {
    newPlot(
      root: HTMLElement,
      data: unknown[],
      layout?: Record<string, unknown>,
      config?: Record<string, unknown>,
    ): Promise<PlotlyElement>
    react(
      root: HTMLElement,
      data: unknown[],
      layout?: Record<string, unknown>,
      config?: Record<string, unknown>,
    ): Promise<PlotlyElement>
  }
  const Plotly: PlotlyModule
  export default Plotly
}
