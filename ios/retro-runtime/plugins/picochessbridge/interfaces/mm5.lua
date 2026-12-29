interface = load_interface("mm4")

function interface.get_module()
	if machine.system.name == "mm5" then
		-- Report HG 550 only when MAME itself confirms the mounted software-list
		-- item. Read-only image metadata; never infer the module from a menu name.
		for _, image in pairs(machine.images) do
			if image.exists and image.loaded_through_softlist and
				image.software_list_name == "mephisto_mm5" and
				image.software_longname == "Mephisto HG 550 Opening Library" then
				return "Mephisto MM V + HG 550"
			end
		end
		return "Mephisto MM V"
	elseif machine.system.name == "mm5a" then
		return "Mephisto MM V v2"
	else
		return machine.system.description
	end
end

function interface.get_author()
	return "Ed Schröder"
end

return interface
