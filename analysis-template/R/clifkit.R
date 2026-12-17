# clifkit helpers for R steps. The runner (`uv run run.py`) sets CLIFKIT_* environment
# variables, so R steps get exactly the same settings and data zones as Python steps
# (see SOP.md in the clif-cloud-env project template):
#   zone 1 core tables   clifkit_table_path()        read in place
#   zone 2 intermediate  clifkit_write_intermediate() PHI-checked parquet
#   zone 3 results       clifkit_write_result()       CSV, optionally staged for release
#   zone 4 release       output/final_no_phi/         only via the runner's release check
# Needs arrow.

.clifkit_vars <- c(
  project = "CLIFKIT_PROJECT", site_name = "CLIFKIT_SITE_NAME", clif_version = "CLIFKIT_CLIF_VERSION",
  data_dir = "CLIFKIT_DATA_DIR", filetype = "CLIFKIT_FILETYPE", timezone = "CLIFKIT_TIMEZONE",
  log_dir = "CLIFKIT_LOG_DIR", intermediate_dir = "CLIFKIT_INTERMEDIATE_DIR",
  results_dir = "CLIFKIT_RESULTS_DIR", candidates_dir = "CLIFKIT_CANDIDATES_DIR",
  min_cell_size = "CLIFKIT_MIN_CELL_SIZE", synthetic = "CLIFKIT_SYNTHETIC"
)

# Same patterns as clifkit.phi (Python) and utils/clif_paths.R.
CLIFKIT_PHI_PATTERNS <- c(
  "date or time"      = "dttm|(^|_)date($|_)|birth|(^|_)dob($|_)|_datetime$|_time$",
  "geography"         = "zip|census|county|fips|state_code|latitude|longitude|address|geocode",
  "direct identifier" = "mrn|ssn|first_name|last_name|patient_name|phone|email"
)
CLIFKIT_AGE_CAP <- 90

clifkit_context <- function() {
  values <- Sys.getenv(.clifkit_vars)
  missing <- .clifkit_vars[!nzchar(values)]
  if (length(missing) > 0) {
    stop("Run this step through the project runner (`uv run run.py`); missing: ",
         paste(missing, collapse = ", "), call. = FALSE)
  }
  ctx <- as.list(stats::setNames(values, names(.clifkit_vars)))
  ctx$min_cell_size <- as.integer(ctx$min_cell_size)
  ctx$synthetic <- identical(ctx$synthetic, "1")
  ctx
}

# Zone 1: path to a CLIF table, e.g. clifkit_table_path(ctx, "hospitalization")
clifkit_table_path <- function(ctx, table) {
  p <- file.path(ctx$data_dir, paste0("clif_", table, ".", ctx$filetype))
  if (!file.exists(p)) stop("CLIF table '", table, "' not found at ", p, call. = FALSE)
  p
}

# Zone 2: intermediates
clifkit_intermediate_path <- function(ctx, name) file.path(ctx$intermediate_dir, name)

clifkit_phi_columns <- function(df, allow = character()) {
  found <- character()
  for (col in setdiff(names(df), allow)) {
    x <- df[[col]]
    if (inherits(x, c("POSIXt", "Date"))) {
      found[col] <- "date or time type"
      next
    }
    hit <- names(CLIFKIT_PHI_PATTERNS)[vapply(CLIFKIT_PHI_PATTERNS, grepl, logical(1),
                                              x = col, ignore.case = TRUE)]
    if (length(hit)) {
      found[col] <- hit[1]
    } else if (grepl("(^|_)age($|_)", col, ignore.case = TRUE) && is.numeric(x) &&
               isTRUE(max(x, na.rm = TRUE) > CLIFKIT_AGE_CAP)) {
      found[col] <- sprintf("age above %d; top-code it", CLIFKIT_AGE_CAP)
    }
  }
  found
}

# Write a parquet intermediate after the PHI check. Columns in `allow` need a reason in the README.
clifkit_write_intermediate <- function(ctx, df, name, allow = character()) {
  flagged <- clifkit_phi_columns(df, allow)
  if (length(flagged)) {
    stop("Not writing ", name, ": possible PHI in ",
         paste0(names(flagged), " (", flagged, ")", collapse = ", "),
         ". Reduce it in memory or pass allow = c(...) and record the reason in the README.",
         call. = FALSE)
  }
  if (!grepl("\\.parquet$", name)) name <- paste0(name, ".parquet")
  path <- clifkit_intermediate_path(ctx, name)
  arrow::write_parquet(df, path)
  invisible(path)
}

# Zone 3: results. release = TRUE also stages the table for the release check, which copies
# it to output/final_no_phi/ only if every count is 0 or >= min_cell_size and no column
# looks like PHI. A person reviews every released file before it is committed.
clifkit_write_result <- function(ctx, df, name, release = FALSE) {
  if (!grepl("\\.csv$", name)) name <- paste0(name, ".csv")
  write <- function(path) utils::write.csv(df, path, row.names = FALSE, fileEncoding = "UTF-8", na = "")
  path <- file.path(ctx$results_dir, name)
  write(path)
  if (release) write(file.path(ctx$candidates_dir, name))
  invisible(path)
}

# Names from clifkit 0.1, kept so older steps keep working.
clifkit_local_path <- clifkit_intermediate_path
clifkit_save_shareable <- function(ctx, df, name) clifkit_write_result(ctx, df, name, release = TRUE)
