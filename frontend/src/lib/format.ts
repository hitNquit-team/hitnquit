const rules = new Intl.PluralRules("uk");

export function plural(n: number, one: string, few: string, many: string): string {
  const form = rules.select(n);
  return form === "one" ? one : form === "few" ? few : many;
}

export const decimal = (n: number, digits: number): string =>
  n.toLocaleString("uk", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const percent = (share: number): string => `${decimal(share * 100, 0)} %`;

const split = (months: number): [number, number] => {
  const whole = Math.round(months);
  return [Math.floor(whole / 12), whole % 12];
};

export const yearsLabel = (years: number): string => `${years} ${plural(years, "рік", "роки", "років")}`;

/** "2 роки 6 місяців" */
export function longTenure(months: number): string {
  const [years, rest] = split(months);
  const parts: string[] = [];
  if (years) parts.push(yearsLabel(years));
  if (rest || !years) parts.push(`${rest} ${plural(rest, "місяць", "місяці", "місяців")}`);
  return parts.join(" ");
}

/** "2 р. 6 міс." */
export function shortTenure(months: number): string {
  const [years, rest] = split(months);
  return [years ? `${years} р.` : "", rest || !years ? `${rest} міс.` : ""].filter(Boolean).join(" ");
}

/** After "близько": "2 років 6 місяців", "1 року", "21 місяця". */
export function aboutTenure(months: number): string {
  const [years, rest] = split(months);
  const genitive = (n: number, one: string, other: string) => `${n} ${n % 10 === 1 && n % 100 !== 11 ? one : other}`;
  const parts: string[] = [];
  if (years) parts.push(genitive(years, "року", "років"));
  if (rest || !years) parts.push(genitive(rest, "місяця", "місяців"));
  return parts.join(" ");
}
