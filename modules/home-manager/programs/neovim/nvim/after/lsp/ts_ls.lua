local typescript = require("config.typescript")

return {
    -- Where the workspace installs TypeScript 7+, tsc serves it instead.
    root_dir = function(bufnr, on_dir)
        local root = typescript.root(bufnr)
        if root and not typescript.tsgo(root) then
            on_dir(root)
        end
    end,
    before_init = function(params, config)
        local tsserver = typescript.tsserver(config.root_dir)
        if tsserver then
            params.initializationOptions =
                vim.tbl_deep_extend("force", params.initializationOptions or {}, { tsserver = { path = tsserver } })
        end
    end,
    init_options = {
        preferences = {
            importModuleSpecifierPreference = "project-relative",
        },
    },
}
