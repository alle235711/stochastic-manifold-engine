/**
 * HeatmapCanvas — dense matrix heatmap drawn on a <canvas> (one pixel per
 * cell, scaled by CSS). Suitable for tens of thousands of cells where an SVG
 * or DOM grid would be too heavy. `pixel(row, col)` returns [r, g, b] or null
 * (transparent). Hovering reports the cell under the cursor via `onHover`;
 * a click reports it via `onCellClick`.
 */

import React, { useEffect, useRef } from "react";

const HeatmapCanvas = ({
    rows,
    cols,
    pixel,
    height = 260,
    testId,
    ariaLabel = "heatmap",
    onHover,
    onCellClick,
}) => {
    const ref = useRef(null);

    useEffect(() => {
        const canvas = ref.current;
        if (!canvas || !rows || !cols || typeof canvas.getContext !== "function") return;
        let ctx = null;
        try {
            ctx = canvas.getContext("2d");
        } catch (_err) {
            ctx = null;                               // e.g. jsdom without canvas
        }
        if (!ctx || typeof ctx.createImageData !== "function") return;
        canvas.width = cols;
        canvas.height = rows;
        const img = ctx.createImageData(cols, rows);
        for (let r = 0; r < rows; r += 1) {
            for (let c = 0; c < cols; c += 1) {
                const rgb = pixel(r, c);
                const o = (r * cols + c) * 4;
                if (rgb) {
                    img.data[o] = rgb[0];
                    img.data[o + 1] = rgb[1];
                    img.data[o + 2] = rgb[2];
                    img.data[o + 3] = 255;
                }
            }
        }
        ctx.putImageData(img, 0, 0);
    }, [rows, cols, pixel]);

    const cellAt = (e) => {
        if (!rows || !cols) return null;
        const rect = e.currentTarget.getBoundingClientRect();
        if (!rect.width || !rect.height) return null;
        const c = Math.min(cols - 1, Math.max(0, Math.floor(((e.clientX - rect.left) / rect.width) * cols)));
        const r = Math.min(rows - 1, Math.max(0, Math.floor(((e.clientY - rect.top) / rect.height) * rows)));
        return { row: r, col: c };
    };
    const handleMove = (e) => {
        if (!onHover) return;
        const cell = cellAt(e);
        if (cell) onHover(cell);
    };
    const handleClick = (e) => {
        if (!onCellClick) return;
        const cell = cellAt(e);
        if (cell) onCellClick(cell);
    };

    return (
        <canvas
            ref={ref}
            data-testid={testId}
            role="img"
            aria-label={ariaLabel}
            onMouseMove={handleMove}
            onClick={handleClick}
            onMouseLeave={() => onHover && onHover(null)}
            style={{
                width: "100%", height, imageRendering: "pixelated", display: "block",
                cursor: onCellClick ? "crosshair" : "default",
            }}
        />
    );
};

export default HeatmapCanvas;
