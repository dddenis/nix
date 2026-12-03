local home = vim.env.HOME
local undo_days = 30

local secret_files = {
    ".env*",
    "*.env",
    "*.pem",
    "*.key",
    "secrets.*",
    ".npmrc",
    ".netrc",
    ".pgpass",
    home .. "/.aws/*",
    home .. "/.ssh/*",
    "/tmp/*",
    "/private/tmp/*",
    "/var/folders/*",
    "/private/var/folders/*",
}

vim.api.nvim_create_autocmd({ "BufNewFile", "BufReadPre", "BufWritePre" }, {
    pattern = secret_files,
    callback = function(event)
        vim.bo[event.buf].swapfile = false
        vim.bo[event.buf].undofile = false
    end,
})

vim.opt.shada = vim.tbl_filter(function(item)
    return not item:match('^[<"]')
end, vim.opt.shada:get())
vim.opt.shada:append("<0")

local undo_folder = vim.fn.stdpath("state") .. "/undo"
local oldest = os.time() - undo_days * 24 * 60 * 60
for name, kind in vim.fs.dir(undo_folder) do
    local path = undo_folder .. "/" .. name
    local stat = kind == "file" and vim.uv.fs_stat(path)
    if stat and stat.mtime.sec < oldest then
        vim.uv.fs_unlink(path)
    end
end
