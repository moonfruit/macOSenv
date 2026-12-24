-- Neovide 会继承父终端的 TERM_PROGRAM，但自身不支持 Kitty 图形协议。
if vim.g.neovide or vim.env.TERM_PROGRAM ~= "iTerm.app" then
  return {}
end

-- 启用 Kitty 的 Unicode 占位符，避免仅用 image.force 时切换缓冲区后残留图片。
vim.env.SNACKS_KITTY = "true"

---@type LazySpec
return {
  { "snacks.nvim", opts = { image = { enabled = true, force = true } } },
}
