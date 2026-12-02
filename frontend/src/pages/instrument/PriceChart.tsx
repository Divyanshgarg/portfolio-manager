import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Transaction } from "../../api/client";
import { usePrices } from "../../api/queries";
import { Card } from "../../components/Card";
import { RangeButtons } from "../../components/RangeButtons";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { type PriceDatum, placeMarkers, pointsTick, priceTick, toPriceSeries, tradeMarkers } from "../../lib/chart";
import { useChartColors } from "../../lib/chartColors";
import { formatDate, type Range, rangeStart, todayInIndia } from "../../lib/dates";
import { formatPoints, formatPrice } from "../../lib/money";

export function PriceTooltip({ active, payload, points = false }:
  { active?: boolean; payload?: { payload: PriceDatum }[]; points?: boolean }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-[4px] border border-line bg-surface p-2 text-xs text-fg shadow">
      <p className="font-medium">{formatDate(d.date)}</p>
      <p>Close {points ? formatPoints(d.closeText) : formatPrice(d.closeText)}</p>
    </div>
  );
}

export function PriceChart({ instrumentId, transactions, points = false }:
  { instrumentId: string; transactions: Transaction[]; points?: boolean }) {
  const [range, setRange] = useState<Range>("1Y");
  const from = rangeStart(range, todayInIndia());
  const prices = usePrices(instrumentId, from);
  const colors = useChartColors();
  const tick = { fill: colors.axis, fontSize: 11 };
  const series = toPriceSeries(prices.data ?? []);
  const markers = placeMarkers(tradeMarkers(transactions, from), series);

  return (
    <Card title="Price history">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted">
          <span className="text-gain">●</span> Buy <span className="ml-2 text-loss">●</span> Sell
        </p>
        <RangeButtons value={range} onChange={setRange} />
      </div>
      {prices.isPending && <Skeleton className="h-64" />}
      {prices.isError && <ErrorState error={prices.error} onRetry={() => prices.refetch()} />}
      {prices.data?.length === 0 && <EmptyState title="No prices in this range" />}
      {prices.data && prices.data.length > 0 && (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={series}>
              <CartesianGrid stroke={colors.grid} vertical={false} />
              <XAxis dataKey="date" tick={tick} stroke={colors.grid} tickFormatter={(d: string) => formatDate(d)} minTickGap={40} tickMargin={10} />
              <YAxis tick={tick} stroke={colors.grid} tickFormatter={points ? pointsTick : priceTick} width={80} domain={["auto", "auto"]} />
              <Tooltip content={<PriceTooltip points={points} />} />
              <Line type="monotone" dataKey="close" name="Close" stroke={colors.line} dot={false} />
              {markers.map((m) => (
                <ReferenceDot key={m.id} x={m.date} y={m.price} r={5}
                  fill={m.kind === "BUY" ? colors.gain : colors.loss} stroke={colors.grid} ifOverflow="extendDomain" />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}
