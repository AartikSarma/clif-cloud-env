# Step 2 (R): discharge category by IMV status, on the CLIF 3.0 vocabulary.
# Reads the row-level cohort from step 1 (an intermediate) and releases an aggregate table.

source(file.path("R", "clifkit.R"))
suppressPackageStartupMessages(library(dplyr))

ctx <- clifkit_context()

# CLIF 2.1 discharge_category -> CLIF 3.0 discharge_category (explicit, version-scoped).
# Check against the mCIDE for your site's data before relying on it.
discharge_2_1_to_3_0 <- c(
  "Home" = "home",
  "Skilled Nursing Facility (SNF)" = "snf",
  "Expired" = "expired",
  "Acute Inpatient Rehab Facility" = "acute_ip_rehab",
  "Assisted Living" = "assisted_living",
  "Other" = "other",
  "Long Term Care Hospital (LTACH)" = "ltach",
  "Hospice" = "hospice",
  "Acute Care Hospital" = "acute_care_hosp",
  "Against Medical Advice (AMA)" = "ama",
  "Group Home" = "group_home",
  "Chemical Dependency" = "chemical_dependency",
  "Shelter" = "shelter",
  "Psychiatric Hospital" = "mental_health_hosp",
  "Jail" = "jail"
)

cohort <- arrow::read_parquet(clifkit_intermediate_path(ctx, "cohort.parquet"))
source_value <- trimws(as.character(cohort$discharge_category))
cohort$discharge_category_3_0 <- if (ctx$clif_version == "2.1") {
  unname(discharge_2_1_to_3_0[source_value])
} else {
  source_value
}

# Keep unmapped values visible instead of dropping them.
unmapped <- is.na(cohort$discharge_category_3_0) & !is.na(source_value)
if (any(unmapped)) {
  message("Unmapped discharge_category values: ", paste(unique(source_value[unmapped]), collapse = ", "))
  cohort$discharge_category_3_0[unmapped] <- "unmapped"
}

counts <- cohort |>
  mutate(imv = if_else(imv, "imv", "no_imv")) |>
  count(imv, discharge_category = discharge_category_3_0, name = "n")

# The release check blocks any count from 1 to min_cell_size - 1. Fold categories with a
# small count in either IMV group into "other" so the table can be released.
rare <- counts |>
  group_by(discharge_category) |>
  filter(any(n > 0 & n < ctx$min_cell_size)) |>
  pull(discharge_category) |>
  unique()
if (length(rare) > 0) message("Folded into 'other' (n < ", ctx$min_cell_size, "): ", paste(rare, collapse = ", "))

table <- counts |>
  mutate(discharge_category = if_else(discharge_category %in% rare, "other", discharge_category)) |>
  count(imv, discharge_category, wt = n, name = "n") |>
  arrange(imv, desc(n))

clifkit_write_result(ctx, table, "discharge_by_imv", release = TRUE)
cat(nrow(table), "rows in discharge_by_imv\n")
