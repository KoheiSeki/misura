import * as Sentry from "@sentry/nextjs";

import { getErrorReportingOptions } from "@/lib/error-reporting";

const options = getErrorReportingOptions();
if (options) {
  Sentry.init(options);
}
