# VELA Dashboard Design System

## North Star
A calm, high-signal BTCUSD trading workstation. The chart is the primary surface; live market, Python Brain, execution and risk telemetry remain legible without visual noise.

## Register
Precise, technical, restrained, institutional. Status copy is factual and never implies an order was filled unless MT5 confirms it.

## Visual language
- Palette: deep navy/obsidian surfaces, arctic blue for navigation and active analysis, emerald for positive/healthy states, red for negative states, amber for caution.
- Typography: Manrope for interface labels and DM Mono for prices, counters, timestamps and execution telemetry.
- Surfaces: layered navy gradients, fine blue-grey borders, restrained inner highlights and soft depth. Avoid heavy glass blur on dense data.
- Motion: brief status pulses and subtle hover elevation only. Respect reduced-motion preferences; never animate data in a way that obscures its value.
- Density: compact but readable. Mobile uses a deliberate stacked layout, two-column status chips and touch-friendly disclosure rows.

## Layout
- Header: brand, symbol, navigation, live price and connection/policy states.
- Primary workspace: position rail and Brain trade radar above the live chart; intelligence panels beside the chart on desktop and below it on narrow screens.
- Operations deck: decision timeline, execution tape and last signal.
- Chart remains the visual anchor and keeps its own responsive height.

## Tokens
Runtime tokens are defined in src/style.css under :root. The Vela chart uses the matching dark palette in src/main.ts and must retain readable grid and candle contrast.

## Anti-references
No neon overload, rainbow gradients, decorative 3D objects, flashing alerts, tiny status labels, or motion that competes with the price chart.

## Accessibility
Maintain visible keyboard focus, readable contrast, semantic controls, touch-friendly targets and reduced-motion support. Important values must remain visible without hover.
