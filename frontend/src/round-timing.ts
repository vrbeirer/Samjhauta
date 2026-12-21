// Minimum visible comparison time for newly received rounds only.
export const comparisonDuration = (round: number) => round === 1 ? 5000 : 7000
